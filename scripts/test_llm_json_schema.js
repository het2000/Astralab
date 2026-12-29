'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { normalizeSchema, responseFormat } = require('./llm-json-schema.js');

test('normalizes nested object, array, and number types', () => {
  const schema = { type: 'OBJECT', properties: {
    entries: { type: 'ARRAY', items: { type: 'NUMBER', minimum: 1.5, maximum: 60 } }
  }, required: ['entries'] };
  assert.deepEqual(normalizeSchema(schema), { type: 'object', properties: {
    entries: { type: 'array', items: { type: 'number', minimum: 1.5, maximum: 60 } }
  }, required: ['entries'] });
});
test('nullable values become a JSON Schema union', () => {
  assert.deepEqual(normalizeSchema({ type: 'NUMBER', nullable: true }), {
    anyOf: [{ type: 'number' }, { type: 'null' }]
  });
});
test('nullable enums permit null without discarding allowed values', () => {
  assert.deepEqual(normalizeSchema({ type: 'STRING', enum: ['low'], nullable: true }), {
    anyOf: [{ type: 'string', enum: ['low'] }, { type: 'null' }]
  });
});
test('nullable false does not add a null branch', () => {
  assert.deepEqual(normalizeSchema({ type: 'BOOLEAN', nullable: false }), { type: 'boolean' });
});
test('conversion does not mutate the input', () => {
  const schema = { type: 'ARRAY', items: { type: 'STRING', nullable: true } };
  const before = JSON.stringify(schema);
  normalizeSchema(schema);
  assert.equal(JSON.stringify(schema), before);
});
test('property names and enum values are not lowercased', () => {
  assert.deepEqual(normalizeSchema({ type: 'OBJECT', properties: {
    BMW: { type: 'STRING', enum: ['DCT'] }
  } }).properties.BMW.enum, ['DCT']);
});
test('missing schema retains plain JSON compatibility', () => {
  assert.deepEqual(responseFormat(), { type: 'json_object' });
});
test('Groq response format carries the schema without imposing unsupported strict rules', () => {
  const result = responseFormat({ type: 'OBJECT', properties: { value: { type: 'NUMBER' } } });
  assert.equal(result.type, 'json_schema');
  assert.equal(result.json_schema.strict, false);
  assert.equal(result.json_schema.schema.properties.value.type, 'number');
});
test('existing union schemas are recursively converted', () => {
  assert.deepEqual(normalizeSchema({ anyOf: [{ type: 'STRING' }, { type: 'NULL' }] }), {
    anyOf: [{ type: 'string' }, { type: 'null' }]
  });
});
test('invalid schema input is rejected', () => {
  for (const invalid of [null, [], 'OBJECT']) assert.throws(() => normalizeSchema(invalid), TypeError);
});
