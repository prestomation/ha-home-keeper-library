import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { parseNumber, parseWhole } from '../src/utils.ts';

const GROUPS = [',', '.', ' ', "'", '\u00a0', '\u202f', '\u2019'];
const grouped = (whole, sep) => String(whole).replace(/\B(?=(\d{3})+$)/g, sep);
const whole = fc.integer({ min: 0, max: 999_999_999 });
const fraction = fc.stringMatching(/^\d{1,4}$/);

describe('parseNumber', () => {
  it.each([
    ['', null],
    ['  ', null],
    [null, null],
    [undefined, null],
    ['0', 0],
    [' 3 ', 3],
    ['7,99', 7.99],
    ['12.', 12],
    ['.5', 0.5],
    ['0,125', 0.125],
    ['1234.567', 1234.567],
    ['1,234.50', 1234.5],
    ['1.234,50', 1234.5],
    ['1,234.567', 1234.567],
    ['1.234.567', 1234567],
    ['1 234,5', 1234.5],
    ["12'345", 12345],
    ['1,234', undefined],
    ['12.345', undefined],
    ['999,999', undefined],
    ['1,234,50', undefined],
    ['1,234,567,8', undefined],
    ['1.234 567', undefined],
    ['12,34.5', undefined],
    ['1234,567.8', undefined],
    ['0,123.4', undefined],
    ['$15', undefined],
    ['12 EUR', undefined],
    ['-5', undefined],
    ['1e3', undefined],
    ['0x10', undefined],
    ['Infinity', undefined],
    ['.', undefined],
    ['abc', undefined],
  ])('reads %j as %j', (text, number) => {
    expect(parseNumber(text)).toBe(number);
  });

  it('reads each number with a decimal part, with any separators', () => {
    const pairs = fc.constantFrom(...['.', ','].flatMap((dec) => ['', ...GROUPS].filter((g) => g !== dec).map((g) => [g, dec])));
    fc.assert(
      fc.property(whole, fraction, pairs, (n, rest, [group, dec]) => {
        // With no group separator in the text, 1,234 is not clear.
        fc.pre(n === 0 || n > 999 || rest.length !== 3);
        expect(parseNumber(`${grouped(n, group)}${dec}${rest}`)).toBe(Number(`${n}.${rest}`));
      }),
    );
  });

  it('reads each whole number with group separators, but not 1 point or comma', () => {
    fc.assert(
      fc.property(whole, fc.constantFrom('', ...GROUPS), (n, group) => {
        const unclear = ['.', ','].includes(group) && n > 999 && n < 1_000_000;
        expect(parseNumber(grouped(n, group))).toBe(unclear ? undefined : n);
      }),
    );
  });

  it('never reads other text as an empty field or as a number', () => {
    fc.assert(
      fc.property(fc.string(), (text) => {
        const number = parseNumber(text);
        expect(number === null).toBe(text.trim() === '');
        if (typeof number === 'number') expect(Number.isFinite(number) && number >= 0 && /^[\d.,' \u00a0\u202f\u2019]+$/.test(text.trim())).toBe(true);
      }),
    );
  });

  it('reads no number that is too large for an exact whole number', () => {
    const max = Number.MAX_SAFE_INTEGER;
    expect(parseNumber(`${max}`)).toBe(max);
    for (const bad of ['9'.repeat(400), `${'9'.repeat(400)},5`, `1${',000'.repeat(130)}`, `${max + 1}`]) expect(parseNumber(bad)).toBeUndefined();
  });

  it('keeps the stored number of a field that did not change', () => {
    fc.assert(
      fc.property(fc.double({ min: 0, max: 1e12, noNaN: true }), (n) => {
        expect(parseNumber(String(n), String(n))).toBe(Number(String(n)));
      }),
    );
    expect(parseNumber('1.234', '1.234')).toBe(1.234);
    expect(parseNumber('1.234', null)).toBeUndefined();
    expect(parseNumber('', '5')).toBeNull();
  });
});

describe('parseWhole', () => {
  it('reads only digits', () => {
    fc.assert(fc.property(whole, (n) => void expect(parseWhole(` ${n} `)).toBe(n)));
    for (const empty of ['', ' ', null, undefined]) expect(parseWhole(empty)).toBeNull();
    for (const bad of ['1.5', '-1', '1e3', 'x', '1 000', '2x']) expect(parseWhole(bad)).toBeUndefined();
    expect(parseWhole(`${Number.MAX_SAFE_INTEGER}`)).toBe(Number.MAX_SAFE_INTEGER);
    for (const bad of ['9'.repeat(400), `${Number.MAX_SAFE_INTEGER + 1}`]) expect(parseWhole(bad)).toBeUndefined();
  });
});
