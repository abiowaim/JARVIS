// Fuzzy wake-word strip tests. Run: node tests/wake.test.mjs
import assert from 'node:assert';
import { stripWakeWord, editDistance } from '../frontend/src/lib/wake.ts';

assert.equal(stripWakeWord('Jarvis, open Chrome'), 'open Chrome');
assert.equal(stripWakeWord('jarvis open chess.com'), 'open chess.com');
assert.equal(stripWakeWord('Jarvis'), '');
assert.equal(stripWakeWord('Jarves, what time is it'), 'what time is it');
assert.equal(stripWakeWord('Jarwis play despacito'), 'play despacito');
assert.equal(stripWakeWord('Jervis, call Ahmed'), 'call Ahmed');
assert.equal(stripWakeWord('Hey Jarvis, open YouTube'), 'open YouTube');
assert.equal(stripWakeWord('open Chrome'), null);
assert.equal(stripWakeWord('the service is slow'), null); // no false positive
assert.equal(stripWakeWord('play the video please'), null);
assert.equal(editDistance('jarvis', 'jarves'), 1);
assert.equal(editDistance('jarvis', 'service'), 4);
console.log('wake.test.mjs: all assertions passed');
