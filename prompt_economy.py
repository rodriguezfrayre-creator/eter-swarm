"""Lossless JSON serialization and removal of schema annotation titles."""
import json


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))



def schema_without_titles(schema):
    """Drop schema annotation titles only; preserve all validation and data.

    Property/definition names called title and const/default/enum values remain
    untouched. Descriptions and constraints are never shortened.
    """
    if not isinstance(schema, dict):
        return schema
    mappings = {'properties', '$defs', 'definitions', 'patternProperties', 'dependentSchemas'}
    singles = {'items', 'additionalProperties', 'unevaluatedProperties', 'contains',
               'propertyNames', 'not', 'if', 'then', 'else', 'additionalItems'}
    arrays = {'allOf', 'anyOf', 'oneOf', 'prefixItems'}
    result = {}
    for key, value in schema.items():
        if key == 'title':
            continue
        if key in mappings and isinstance(value, dict):
            value = {name: schema_without_titles(node) for name, node in value.items()}
        elif key in singles:
            value = ([schema_without_titles(node) for node in value] if isinstance(value, list)
                     else schema_without_titles(value))
        elif key in arrays and isinstance(value, list):
            value = [schema_without_titles(node) for node in value]
        result[key] = value
    return result
