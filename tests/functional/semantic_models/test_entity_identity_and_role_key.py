import json
import os
from typing import Any, Dict, List
from unittest import mock

import pytest
from metricflow_semantic_interfaces.implementations.elements.entity import (
    PydanticEntity,
)
from metricflow_semantic_interfaces.implementations.role_key import (
    PydanticRoleKey,
)
from metricflow_semantic_interfaces.implementations.semantic_model import (
    PydanticSemanticModel,
)
from metricflow_semantic_interfaces.type_enums import EntityType

from dbt.contracts.graph.manifest import Manifest
from dbt.events.types import CustomKeyInObjectDeprecation
from dbt.tests.util import run_dbt
from dbt_common.events.base_types import BaseEvent
from dbt_common.events.event_catcher import EventCatcher
from tests.functional.assertions.test_runner import dbtTestRunner
from tests.functional.semantic_models.fixtures import simple_metricflow_time_spine_sql

requires_entity_identity_support = pytest.mark.skipif(
    "entity" not in PydanticEntity.__fields__
    or "role_key" not in PydanticSemanticModel.__fields__
    or "values" not in PydanticRoleKey.__fields__,
    reason="the installed MetricFlow does not support Entity.entity or role_key values",
)

users_sql = """
select
  1 as id,
  current_timestamp as created_at
"""

listing_scores_sql = """
select
  1 as id,
  1 as user_id,
  'guest' as score_kind,
  4 as grade,
  current_timestamp as created_at
"""

users_v1_yml = """
  - name: users
    model: ref('users')
    defaults:
      agg_time_dimension: created_at
    entities:
      - name: user
        type: primary
        expr: id
    dimensions:
      - name: created_at
        type: time
        type_params:
          time_granularity: day
    measures:
      - name: user_count
        agg: count
        expr: id
        create_metric: true
"""

listing_scores_v1_yml = """
  - name: listing_scores
    model: ref('listing_scores')
    defaults:
      agg_time_dimension: created_at
    entities:
      - name: listing_score
        type: primary
        expr: id
      - name: rated_user
        type: foreign
        entity: user
        expr: user_id
    dimensions:
      - name: score_kind
        type: categorical
      - name: grade
        type: categorical
      - name: created_at
        type: time
        type_params:
          time_granularity: day
    measures:
      - name: score_count
        agg: count
        expr: id
        create_metric: true
    role_key:
      dimension: score_kind
      values: [guest, host]
      entities:
        - entity: rated_user
          type: foreign
          role_types:
            - role: guest
              type: unique
            - role: host
              type: foreign
"""

schema_v1_yml = "version: 2\n\nsemantic_models:" + users_v1_yml + listing_scores_v1_yml

schema_v2_yml = """
models:
  - name: users
    semantic_model: true
    agg_time_dimension: created_at
    columns:
      - name: id
        entity:
          name: user
          type: primary
      - name: created_at
        granularity: day
        dimension:
          type: time
    metrics:
      - name: user_count
        type: simple
        agg: count
        expr: id
  - name: listing_scores
    semantic_model: true
    agg_time_dimension: created_at
    role_key:
      dimension: score_kind
      values: [guest, host]
      entities:
        - entity: rated_user
          type: foreign
          role_types:
            - role: guest
              type: unique
            - role: host
              type: foreign
        - entity: derived_rated_user
          role_types:
            - role: guest
              type: unique
    columns:
      - name: id
        entity:
          name: listing_score
          type: primary
      - name: user_id
        entity:
          name: rated_user
          type: foreign
          entity: user
      - name: score_kind
        dimension: categorical
      - name: grade
        dimension: categorical
      - name: created_at
        granularity: day
        dimension:
          type: time
    derived_semantics:
      entities:
        - name: derived_rated_user
          type: foreign
          entity: user
          expr: user_id
    metrics:
      - name: score_count
        type: simple
        agg: count
        expr: id
"""

schema_v1_with_role_yml = schema_v1_yml.split("    role_key:")[0].replace(
    "        entity: user\n", "        role: guest\n"
)


def models_with(schema_yml: str) -> Dict[str, str]:
    return {
        "users.sql": users_sql,
        "listing_scores.sql": listing_scores_sql,
        "metricflow_time_spine.sql": simple_metricflow_time_spine_sql,
        "schema.yml": schema_yml,
    }


def read_semantic_models(project) -> Dict[str, Any]:
    with open(os.path.join(project.project_root, "target", "semantic_manifest.json")) as fp:
        semantic_manifest = json.load(fp)
    return {sm["name"]: sm for sm in semantic_manifest["semantic_models"]}


EXPECTED_ROLE_KEY_V1 = {
    "dimension": "score_kind",
    "values": ["guest", "host"],
    "entities": [
        {
            "entity": "rated_user",
            "type": "foreign",
            "role_types": [
                {"role": "guest", "type": "unique"},
                {"role": "host", "type": "foreign"},
            ],
        }
    ],
}


class TestEntityIdentityAndRoleKeyV1:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v1_yml)

    def test_fields_reach_manifest(self, project):
        manifest = run_dbt(["parse"])
        assert isinstance(manifest, Manifest)

        listing_scores = manifest.semantic_models["semantic_model.test.listing_scores"]
        entities = {entity.name: entity for entity in listing_scores.entities}
        assert entities["rated_user"].entity == "user"
        assert entities["rated_user"].identity == "user"
        assert entities["listing_score"].entity is None
        assert entities["listing_score"].identity == "listing_score"

        role_key = listing_scores.role_key
        assert role_key is not None
        assert role_key.dimension == "score_kind"
        assert [entity.entity for entity in role_key.entities] == ["rated_user"]
        role_key_entity = role_key.entities[0]
        assert role_key_entity.type == EntityType.FOREIGN
        assert [(override.role, override.type) for override in role_key_entity.role_types] == [
            ("guest", EntityType.UNIQUE),
            ("host", EntityType.FOREIGN),
        ]

        users = manifest.semantic_models["semantic_model.test.users"]
        assert users.role_key is None


@requires_entity_identity_support
class TestSemanticManifestEntityIdentityAndRoleKeyV1:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v1_yml)

    def test_fields_reach_semantic_manifest(self, project):
        run_dbt(["parse"])
        semantic_models = read_semantic_models(project)

        listing_scores = semantic_models["listing_scores"]
        entities = {entity["name"]: entity for entity in listing_scores["entities"]}
        assert entities["rated_user"]["entity"] == "user"
        assert entities["listing_score"]["entity"] is None
        assert listing_scores["role_key"] == EXPECTED_ROLE_KEY_V1
        assert semantic_models["users"]["role_key"] is None


@requires_entity_identity_support
class TestSemanticManifestEntityIdentityAndRoleKeyV2:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v2_yml)

    def test_fields_reach_manifest_and_semantic_manifest(self, project):
        manifest = run_dbt(["parse"])
        assert isinstance(manifest, Manifest)

        listing_scores = manifest.semantic_models["semantic_model.test.listing_scores"]
        entities = {entity.name: entity for entity in listing_scores.entities}
        assert entities["rated_user"].entity == "user"
        assert entities["derived_rated_user"].entity == "user"
        assert entities["listing_score"].entity is None
        assert listing_scores.role_key is not None
        assert listing_scores.role_key.dimension == "score_kind"

        semantic_listing_scores = read_semantic_models(project)["listing_scores"]
        semantic_entities = {
            entity["name"]: entity for entity in semantic_listing_scores["entities"]
        }
        assert semantic_entities["rated_user"]["entity"] == "user"
        assert semantic_entities["derived_rated_user"]["entity"] == "user"
        assert semantic_entities["listing_score"]["entity"] is None
        assert semantic_listing_scores["role_key"] == {
            "dimension": "score_kind",
            "values": ["guest", "host"],
            "entities": [
                EXPECTED_ROLE_KEY_V1["entities"][0],
                {
                    "entity": "derived_rated_user",
                    "type": None,
                    "role_types": [{"role": "guest", "type": "unique"}],
                },
            ],
        }


def invoke_parse_and_collect_validation_errors(project) -> List[BaseEvent]:
    events: List[BaseEvent] = []
    result = dbtTestRunner(callbacks=[events.append]).invoke(["parse"])
    assert not result.success
    return [e for e in events if e.info.name == "SemanticValidationFailure"]


@requires_entity_identity_support
class TestInvalidRoleKeyV1:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(
            schema_v1_yml.replace("dimension: score_kind", "dimension: missing_kind")
        )

    def test_unknown_role_key_dimension_fails_parse(self, project):
        validation_errors = invoke_parse_and_collect_validation_errors(project)
        assert any("`missing_kind`" in e.info.msg for e in validation_errors)


@requires_entity_identity_support
class TestInvalidRoleKeyV2:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(
            schema_v2_yml.replace("dimension: score_kind", "dimension: missing_kind")
        )

    def test_unknown_role_key_dimension_fails_parse(self, project):
        validation_errors = invoke_parse_and_collect_validation_errors(project)
        assert any("`missing_kind`" in e.info.msg for e in validation_errors)


@requires_entity_identity_support
class TestUnknownEntityIdentity:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v1_yml.replace("entity: user", "entity: missing_user"))

    def test_unknown_identity_fails_parse(self, project):
        validation_errors = invoke_parse_and_collect_validation_errors(project)
        assert any("`missing_user`" in e.info.msg for e in validation_errors)


class TestDeprecatedEntityRole:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v1_with_role_yml)

    def test_role_still_parses(self, project):
        manifest = run_dbt(["parse"])
        assert isinstance(manifest, Manifest)
        listing_scores = manifest.semantic_models["semantic_model.test.listing_scores"]
        entities = {entity.name: entity for entity in listing_scores.entities}
        assert entities["rated_user"].role == "guest"
        assert entities["rated_user"].entity is None


@mock.patch("dbt.jsonschemas.jsonschemas._JSONSCHEMA_SUPPORTED_ADAPTERS", {"postgres"})
class TestNoYamlSchemaWarningsV1:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v1_yml)

    def test_no_custom_key_warning(self, project):
        event_catcher = EventCatcher(CustomKeyInObjectDeprecation)
        run_dbt(["parse", "--no-partial-parse"], callbacks=[event_catcher.catch])
        assert [e.data.key for e in event_catcher.caught_events] == []


@mock.patch("dbt.jsonschemas.jsonschemas._JSONSCHEMA_SUPPORTED_ADAPTERS", {"postgres"})
class TestNoYamlSchemaWarningsV2:
    @pytest.fixture(scope="class")
    def models(self):
        return models_with(schema_v2_yml)

    def test_no_custom_key_warning(self, project):
        event_catcher = EventCatcher(CustomKeyInObjectDeprecation)
        run_dbt(["parse", "--no-partial-parse"], callbacks=[event_catcher.catch])
        assert [e.data.key for e in event_catcher.caught_events] == []
