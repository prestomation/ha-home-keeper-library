// A render must not stop the user who types in a field or presses a button.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { errorText } from '../src/api';
import { renderKeepFocus, watchPress } from '../src/dom';
import { isPartOfYear } from '../src/utils';

let root;
let box;
const $ = (key) => box.querySelector(`[data-k="${key}"]`);
const render = (html) => renderKeepFocus(root, box, html);

beforeEach(() => {
  const host = document.body.appendChild(document.createElement('div'));
  root = host.attachShadow({ mode: 'open' });
  box = root.appendChild(document.createElement('div'));
});
afterEach(() => {
  root.host.remove();
  vi.useRealTimers();
});

const field = (value, { of = 'b1', type = 'date', extra = '' } = {}) =>
  `<p>${extra}</p><div data-of="${of}"><label>${extra}<input type="${type}" data-k="f" value="${value}"></label></div>`;

describe('renderKeepFocus', () => {
  it.each(['date', 'number', 'text', 'search'])('keeps the focused %s field in the page', (type) => {
    const [old, typed, next] = type === 'date' ? ['2024-01-01', '2024-03-04', '2024-05-06'] : ['1', '12', '3'];
    render(field(old, { type }));
    const input = $('f');
    input.focus();
    input.value = typed;
    render(field(next, { type, extra: 'new' }));
    expect($('f')).toBe(input);
    expect(root.activeElement).toBe(input);
    expect([input.value, input.defaultValue, box.textContent]).toEqual([typed, next, 'newnew']);
  });

  it('shows the new value in a focused field with no change', () => {
    render(field('1', { type: 'number' }));
    $('f').focus();
    $('f').value = '1';
    render(field('3', { type: 'number' }));
    expect($('f').value).toBe('3');
  });

  it('does not write into a date that is not complete', () => {
    render(field(''));
    const input = $('f');
    input.focus();
    Object.defineProperty(input, 'validity', { value: { badInput: true } });
    const set = vi.fn();
    Object.defineProperty(input, 'value', { get: () => '', set });
    render(field('2024-01-01'));
    expect($('f')).toBe(input);
    expect(set).not.toHaveBeenCalled();
    expect(input.getAttribute('value')).toBe('');
  });

  describe('a focused select', () => {
    const select = (value, names = ['a', 'b', 'c'], tag = 'div') =>
      `<${tag} data-of="b1"><select data-k="f">${names.map((n) => `<option value="${n}"${n === value ? ' selected' : ''}>${n}</option>`).join('')}</select></${tag}>`;
    const open = (html) => {
      render(html);
      $('f').focus();
      return [$('f'), $('f').options[0]];
    };

    it('stays in the page with its list, and shows the new value', () => {
      const [input, option] = open(select('a'));
      render(select('b'));
      expect([$('f') === input, input.options[0] === option, input.value]).toEqual([true, true, 'b']);
      expect(root.activeElement).toBe(input);
    });

    it('gets new options', () => {
      const [input] = open(select('a'));
      render(select('d', ['a', 'd']));
      expect([$('f') === input, [...input.options].map((o) => o.text), input.value]).toEqual([true, ['a', 'd'], 'd']);
    });

    it.each([[['a', 'b', 'c']], [['a', 'c']]])('keeps a choice in a form that is not saved, with the options %s', (names) => {
      const [input] = open(select('a', undefined, 'form'));
      input.value = 'c';
      render(select('a', names, 'form'));
      expect([$('f') === input, input.value]).toEqual([true, 'c']);
    });
  });

  it('keeps a focused text area with its caret', () => {
    const area = (text) => `<form data-of="b1"><textarea data-k="f">${text}</textarea></form>`;
    render(area('old'));
    const input = $('f');
    input.focus();
    input.value = 'typed text';
    input.setSelectionRange(2, 2);
    render(area('new'));
    expect($('f')).toBe(input);
    expect([input.value, input.defaultValue, input.selectionStart]).toEqual(['typed text', 'new', 2]);
  });

  it('makes a new field for another record or another type', () => {
    for (const other of [{ of: 'b2' }, { type: 'number' }]) {
      render(field('1', { type: 'text' }));
      const input = $('f');
      input.focus();
      input.value = '2';
      render(field('3', { type: 'text', ...other }));
      expect($('f')).not.toBe(input);
      expect($('f').value).toBe('3');
      expect(root.activeElement).toBe($('f'));
    }
  });
});

describe('watchPress', () => {
  const fire = (target, type, more = {}) => target.dispatchEvent(Object.assign(new Event(type, { bubbles: true, composed: true }), more));
  let draw;
  let mustWait;
  beforeEach(() => {
    vi.useFakeTimers();
    box.innerHTML = '<button><span>B</span></button><i>x</i><label>L<input type="checkbox"></label><label><select></select></label><input type="text">';
    draw = vi.fn(() => mustWait());
    mustWait = watchPress(root, draw);
  });

  it.each(['pointerup', 'pointercancel'])('waits until %s, and then renders 1 time', (end) => {
    expect(mustWait()).toBe(false);
    fire(box.querySelector('span'), 'pointerdown');
    expect([mustWait(), mustWait()]).toEqual([true, true]);
    fire(window, end);
    expect(mustWait()).toBe(true);
    vi.runAllTimers();
    expect(draw).toHaveBeenCalledTimes(1);
    expect(mustWait()).toBe(false);
  });

  it('waits for the click that comes some time after the release', () => {
    fire(box.querySelector('button'), 'pointerdown');
    mustWait();
    fire(window, 'pointerup');
    vi.advanceTimersByTime(100);
    expect(draw).not.toHaveBeenCalled();
    fire(box.querySelector('button'), 'click');
    vi.advanceTimersByTime(0);
    expect(draw).toHaveBeenCalledTimes(1);
  });

  it.each(['button', 'input[type="checkbox"]'])('waits for a press of the space bar on %s', (selector) => {
    const target = box.querySelector(selector);
    fire(target, 'keydown', { key: ' ' });
    expect(mustWait()).toBe(true);
    vi.advanceTimersByTime(2000);
    fire(target, 'keydown', { key: ' ', repeat: true });
    fire(target, 'keyup', { key: ' ' });
    fire(target, 'click');
    expect(mustWait()).toBe(false);
    vi.advanceTimersByTime(0);
    expect(draw).toHaveBeenCalledTimes(1);
  });

  it('does not wait for the keys that type a text', () => {
    fire(box.querySelector('input[type="text"]'), 'keydown', { key: ' ' });
    fire(box.querySelector('button'), 'keydown', { key: 'a' });
    expect(mustWait()).toBe(false);
  });

  it('waits for a press on a checkbox or its label, but not on a select', () => {
    fire(box.querySelector('select'), 'pointerdown');
    expect(mustWait()).toBe(false);
    for (const selector of ['label', 'input[type="checkbox"]']) {
      fire(box.querySelector(selector), 'pointerdown');
      expect(mustWait()).toBe(true);
      fire(box.querySelector(selector), 'click');
      expect(mustWait()).toBe(false);
    }
  });

  it('does not wait for a right click', () => {
    const ev = new MouseEvent('pointerdown', { bubbles: true, button: 2 });
    box.querySelector('button').dispatchEvent(ev);
    expect(mustWait()).toBe(false);
  });

  it('lets the handler of the click render', () => {
    const seen = [];
    root.addEventListener('click', () => seen.push(mustWait()));
    fire(box.querySelector('button'), 'pointerdown');
    fire(window, 'pointerup');
    fire(box.querySelector('button'), 'click');
    expect(seen).toEqual([false]);
    vi.runAllTimers();
    expect(draw).not.toHaveBeenCalled();
  });

  it('does not wait for a press on other content, and not for all time', () => {
    fire(box.querySelector('i'), 'pointerdown');
    expect(mustWait()).toBe(false);
    fire(box.querySelector('button'), 'pointerdown');
    expect(mustWait()).toBe(true);
    vi.advanceTimersByTime(3000);
    expect(draw).toHaveBeenCalledTimes(1);
    expect(mustWait()).toBe(false);
  });
});

it('reads the message of each kind of error', () => {
  const body = { message: 'The file is not a CSV file.' };
  expect(errorText({ error: 'Response error: 400', status_code: 400, body })).toBe(body.message);
  expect(errorText({ error: 'Response error: 502', status_code: 502, body: '<html>' })).toBe('Response error: 502');
  expect(errorText({ error: 'Request error', body: null })).toBe('Request error');
  expect([new Error('No'), { code: 'x', message: 'Bad' }, 'text', null].map(errorText)).toEqual(['No', 'Bad', 'text', 'null']);
});

it('knows a year that is not complete', () => {
  expect(['0002-01-04', '0202-01-04', '2024-01-04', ''].map(isPartOfYear)).toEqual([true, true, false, false]);
});
