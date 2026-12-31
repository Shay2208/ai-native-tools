import test from 'node:test';
import assert from 'node:assert/strict';
import { detectPlatform } from '../service/platforms.mjs';

test('主题方括号标签命中头条', () => {
  const hit = detectPlatform('【头条GEO内容】12月选题', []);
  assert.equal(hit?.platform.id, 'toutiao');
  assert.match(hit.evidence, /^subject:/);
});

test('主题包含头条时命中', () => {
  const hit = detectPlatform('请发布头条稿件', ['附件.zip']);
  assert.equal(hit?.platform.id, 'toutiao');
});

test('附件名命中头条', () => {
  const hit = detectPlatform('日常投稿', ['demo-toutiao-geo.zip']);
  assert.equal(hit?.platform.id, 'toutiao');
  assert.match(hit.evidence, /^attachment:/);
});

test('无命中返回 null', () => {
  assert.equal(detectPlatform('普通邮件', ['附件.zip']), null);
});

test('空主题与空附件列表返回 null', () => {
  assert.equal(detectPlatform(undefined, undefined), null);
});
