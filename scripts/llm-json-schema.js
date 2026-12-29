/* Original Astralab compatibility helper; no application/vendor source. */
(function (root) {
  'use strict';
  function normalizeSchema(schema) {
    if (!schema || typeof schema !== 'object' || Array.isArray(schema)) {
      throw new TypeError('Expected a schema object');
    }
    const result = {};
    for (const [key, value] of Object.entries(schema)) {
      if (key === 'nullable') continue;
      if (key === 'type') {
        result.type = Array.isArray(value)
          ? value.map(item => String(item).toLowerCase()) : String(value).toLowerCase();
      } else if (key === 'properties') {
        result.properties = Object.fromEntries(Object.entries(value).map(
          ([name, child]) => [name, normalizeSchema(child)]));
      } else if (key === 'items') {
        result.items = normalizeSchema(value);
      } else if (['anyOf', 'oneOf', 'allOf'].includes(key)) {
        result[key] = value.map(normalizeSchema);
      } else {
        result[key] = value;
      }
    }
    if (schema.nullable === true) {
      // A null branch also permits null when the original schema has an enum.
      return { anyOf: [result, { type: 'null' }] };
    }
    return result;
  }
  function responseFormat(schema) {
    return schema ? {
      type: 'json_schema',
      json_schema: { name: 'car_battle_response', strict: false, schema: normalizeSchema(schema) }
    } : { type: 'json_object' };
  }
  root.carBattleJsonResponseFormat = responseFormat;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { normalizeSchema, responseFormat };
  }
})(typeof window !== 'undefined' ? window : globalThis);
