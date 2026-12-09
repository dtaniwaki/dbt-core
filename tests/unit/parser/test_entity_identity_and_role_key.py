import pytest
from metricflow_semantic_interfaces.type_enums import EntityType

from dbt.artifacts.resources import Entity, RoleKey, RoleKeyEntity, RoleTypeOverride
from dbt.contracts.graph.unparsed import (
    UnparsedColumn,
    UnparsedColumnEntityV2,
    UnparsedDerivedEntityV2,
    UnparsedEntity,
    UnparsedModelUpdate,
    UnparsedRoleKey,
    UnparsedSemanticModel,
)
from dbt.parser.schema_yaml_readers import SemanticModelParser
from dbt_common.dataclass_schema import ValidationError

ROLE_KEY_DICT = {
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
        },
        {"entity": "listing"},
    ],
}

MODEL_UPDATE_BASE = {
    "name": "listing_scores",
    "original_file_path": "models/schema.yml",
    "yaml_key": "models",
    "package_name": "test",
}


def _parser() -> SemanticModelParser:
    return SemanticModelParser.__new__(SemanticModelParser)


class TestEntityIdentity:
    def test_unparsed_entity_accepts_entity(self):
        unparsed = UnparsedEntity.from_dict(
            {"name": "rated_user", "type": "foreign", "entity": "user"}
        )
        assert unparsed.entity == "user"

    def test_unparsed_entity_still_accepts_role(self):
        unparsed = UnparsedEntity.from_dict(
            {"name": "rated_user", "type": "foreign", "role": "guest"}
        )
        assert unparsed.role == "guest"
        assert unparsed.entity is None

    def test_unparsed_column_entity_v2_accepts_entity(self):
        unparsed = UnparsedColumn.from_dict(
            {
                "name": "user_id",
                "entity": {"name": "rated_user", "type": "foreign", "entity": "user"},
            }
        )
        assert isinstance(unparsed.entity, UnparsedColumnEntityV2)
        assert unparsed.entity.entity == "user"

    def test_unparsed_derived_entity_v2_accepts_entity(self):
        unparsed = UnparsedDerivedEntityV2.from_dict(
            {"name": "rated_user", "type": "foreign", "entity": "user", "expr": "user_id"}
        )
        assert unparsed.entity == "user"

    def test_entity_is_passed_to_resource_entity(self):
        entities = _parser()._get_entities(
            [
                UnparsedEntity(name="rated_user", type="foreign", entity="user"),
                UnparsedEntity(name="listing_score", type="primary"),
            ]
        )
        assert [(entity.name, entity.entity) for entity in entities] == [
            ("rated_user", "user"),
            ("listing_score", None),
        ]

    def test_identity_defaults_to_name(self):
        assert Entity(name="user", type=EntityType.PRIMARY).identity == "user"
        assert Entity(name="rated_user", type=EntityType.FOREIGN, entity="user").identity == "user"


class TestRoleKey:
    def test_unparsed_semantic_model_accepts_role_key(self):
        unparsed = UnparsedSemanticModel.from_dict(
            {"name": "listing_scores", "model": "ref('listing_scores')", "role_key": ROLE_KEY_DICT}
        )
        assert unparsed.role_key == UnparsedRoleKey.from_dict(ROLE_KEY_DICT)

    def test_unparsed_model_update_accepts_role_key(self):
        unparsed = UnparsedModelUpdate.from_dict(
            {**MODEL_UPDATE_BASE, "semantic_model": True, "role_key": ROLE_KEY_DICT}
        )
        assert unparsed.role_key == UnparsedRoleKey.from_dict(ROLE_KEY_DICT)

    def test_role_key_is_optional(self):
        unparsed = UnparsedModelUpdate.from_dict(MODEL_UPDATE_BASE)
        assert unparsed.role_key is None

    def test_role_key_requires_dimension(self):
        with pytest.raises(ValidationError):
            UnparsedRoleKey.validate({"values": "dynamic", "entities": []})

    def test_role_key_rejects_unknown_field(self):
        with pytest.raises(ValidationError):
            UnparsedRoleKey.validate({"dimension": "score_kind", "values": "dynamic", "roles": []})

    def test_role_type_override_requires_type(self):
        with pytest.raises(ValidationError):
            UnparsedRoleKey.validate(
                {
                    "dimension": "score_kind",
                    "values": "dynamic",
                    "entities": [{"entity": "a", "role_types": [{"role": "x"}]}],
                }
            )

    def test_role_key_converts_to_resource(self):
        role_key = _parser()._get_role_key(UnparsedRoleKey.from_dict(ROLE_KEY_DICT))
        assert role_key == RoleKey(
            dimension="score_kind",
            values=["guest", "host"],
            entities=[
                RoleKeyEntity(
                    entity="rated_user",
                    type=EntityType.FOREIGN,
                    role_types=[
                        RoleTypeOverride(role="guest", type=EntityType.UNIQUE),
                        RoleTypeOverride(role="host", type=EntityType.FOREIGN),
                    ],
                ),
                RoleKeyEntity(entity="listing"),
            ],
        )

    def test_role_key_requires_values(self):
        with pytest.raises(ValidationError):
            UnparsedRoleKey.validate({"dimension": "score_kind"})

    def test_role_key_accepts_dynamic_values(self):
        role_key = UnparsedRoleKey.from_dict({"dimension": "score_kind", "values": "dynamic"})
        assert role_key.values == "dynamic"
        assert _parser()._get_role_key(role_key).values == "dynamic"

    def test_role_key_rejects_other_string_values(self):
        with pytest.raises(ValidationError):
            UnparsedRoleKey.validate({"dimension": "score_kind", "values": "guest"})

    def test_missing_role_key_converts_to_none(self):
        assert _parser()._get_role_key(None) is None
