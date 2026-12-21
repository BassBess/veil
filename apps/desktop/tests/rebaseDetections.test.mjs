import { test } from 'node:test';
import assert from 'node:assert/strict';
import { rebaseDetections, rebaseExclusions } from '../src/rebaseDetections.ts';

const entity = (text, start, end, status = 'accepted') => ({ id: 'kept-id', entity_type: 'PERSON', text, start, end, status, confidence: .9 });

test('preserves review decisions and categories while shifting Unicode positions', () => {
  const item = entity('John', 0, 4);
  const [result] = rebaseDetections('John lives here', '😀 John lives here', [item]);
  assert.deepEqual(result, { ...item, start: 2, end: 6 });
});
test('edits outside the detection preserve accepted and rejected decisions', () => {
  for (const status of ['accepted', 'rejected']) {
    const item = entity('John', 0, 4, status);
    assert.deepEqual(rebaseDetections('John lives here', 'John lives there', [item]), [item]);
  }
});
test('replacement inside a detection updates text and resets review', () => {
  const [result] = rebaseDetections('John Smith', 'Jane Smith', [entity('John Smith', 0, 10)]);
  assert.equal(result.text, 'Jane Smith');
  assert.equal(result.status, 'pending');
  assert.equal(result.confidence, null);
  assert.equal(result.id, 'kept-id');
});
test('deletion retains the item for correction or rejection instead of losing review history', () => {
  const [result] = rebaseDetections('John lives here', ' lives here', [entity('John', 0, 4)]);
  assert.equal(result.text, 'John');
  assert.equal(result.needsCorrection, true);
  assert.equal(result.status, 'pending');
  assert.equal(result.start, result.end);
  const [stillDetached] = rebaseDetections(' lives here', 'X lives here', [result]);
  assert.equal(stillDetached.needsCorrection, true);
  assert.equal(stillDetached.start, stillDetached.end);
});
test('insertions at range boundaries shift or preserve without resetting review', () => {
  const item = entity('John', 0, 4);
  assert.equal(rebaseDetections('John', 'John!', [item])[0].status, 'accepted');
  assert.deepEqual(rebaseDetections('John', '!John', [item])[0], { ...item, start: 1, end: 5 });
});
test('insertion within a range updates its text and length', () => {
  const [result] = rebaseDetections('John', 'Jo😀hn', [entity('John', 0, 4)]);
  assert.equal(result.text, 'Jo😀hn');
  assert.equal(result.end, 5);
  assert.equal(result.status, 'pending');
});

test('native edit offsets distinguish adjacent identical values after an emoji', () => {
  const before = '🧪MiraMira';
  const after = '🧪Mira';
  const first = entity('Mira', 1, 5);
  const second = { ...entity('Mira', 5, 9), id: 'separate-id', status: 'rejected' };
  const [deleted, kept] = rebaseDetections(before, after, [first, second],
    { edit: { start: 2, end: 6, type: 'deleteContentBackward' } });
  assert.equal(deleted.needsCorrection, true);
  assert.deepEqual(kept, { ...second, start: 1, end: 5 });
});

test('editor changes inside a range or at a joined word require an individual decision', () => {
  const item = entity('John', 0, 4);
  for (const next of ['Jon', 'Johnny']) {
    const [changed] = rebaseDetections('John', next, [item], { requireIndividualReview: true });
    assert.equal(changed.status, 'pending');
    assert.equal(changed.requires_review, true);
  }
  const [unaffected] = rebaseDetections('John', 'John!', [item], { requireIndividualReview: true });
  assert.deepEqual(unaffected, item);
});

test('unrelated Unicode edits preserve exclusions while touched exclusions expire', () => {
  const row = { start: 0, end: 3, text: 'Ann', reason: 'excluded' };
  assert.deepEqual(rebaseExclusions('Ann', '😀 Ann', [row]), [{ ...row, start: 2, end: 5 }]);
  assert.deepEqual(rebaseExclusions('Ann', 'Anna', [row]), []);
  assert.deepEqual(rebaseExclusions('Ann', 'Ava', [row]), []);
});

test('ambiguous deletion with no native edit range never transfers opposite decisions', () => {
  const first = entity('Mira', 1, 5, 'rejected');
  const second = { ...entity('Mira', 6, 10), id: 'second' };
  const before = '🧪Mira Mira';
  const after = '🧪Mira';
  const ambiguous = rebaseDetections(before, after, [first, second]);
  assert.ok(ambiguous.every(item => item.needsCorrection && item.status === 'pending'));
  const [removed, kept] = rebaseDetections(before, after, [first, second], {
    edit: {start: 2, end: 7, type: 'deleteByCut', previous: before},
  });
  assert.ok(removed.needsCorrection);
  assert.deepEqual(kept, { ...second, start: 1, end: 5 });
  const [left, removedRight] = rebaseDetections(before, after, [first, second], {
    edit: {start: 6, end: 11, type: 'deleteByCut', previous: before},
  });
  assert.deepEqual(left, first);
  assert.ok(removedRight.needsCorrection);
});
