// A render helper that keeps the focus and the caret across an innerHTML render.
// Every control has a stable `data-k` attribute for this.

import { isPartOfYear, parseNumber, parseWhole } from './utils';

/** The input types that keep what the user types across a render, also with no form. */
const TEXT_TYPES = ['text', 'search', 'number', 'date'];

/** The elements from the child of *top* down to *el*. */
function pathTo(top: Node, el: Element): Element[] {
  const path: Element[] = [];
  for (let node: Element | null = el; node && node !== top; node = node.parentElement) path.unshift(node);
  return path;
}

function copyAttributes(to: Element, from: Element): void {
  for (const name of to.getAttributeNames()) if (!from.hasAttribute(name)) to.removeAttribute(name);
  // A new `value` removes a date or a number that is not complete.
  const isPart = to instanceof HTMLInputElement && to.validity.badInput;
  for (const name of from.getAttributeNames()) {
    if (isPart && name === 'value') continue;
    const value = from.getAttribute(name)!;
    if (to.getAttribute(name) !== value) to.setAttribute(name, value);
  }
}

/** Give *to* the options of *from*. With the same options, an open list stays open. */
function copyChoices(to: HTMLSelectElement, from: HTMLSelectElement): void {
  const old = [...to.options];
  const now = [...from.options];
  const same = old.length === now.length && old.every((o, i) => o.value === now[i].value && o.text === now[i].text);
  if (same) old.forEach((o, i) => o.defaultSelected !== now[i].defaultSelected && (o.defaultSelected = now[i].defaultSelected));
  else to.replaceChildren(...now);
}

/**
 * Set *html* into *container*, but keep the element that matches *keep* and its
 * children in the page. The elements on the path to it change in place, and the
 * other elements are replaced. A browser can pause a video that leaves the page,
 * so this keeps the camera video in the page. Returns false, with no change, if the old or
 * the new markup has no such element, if it is for another record, or if the 2 paths have
 * different tags.
 */
export function replaceKeeping(container: HTMLElement, html: string, keep: string): boolean {
  const old = container.querySelector(keep);
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  const neu = tpl.content.querySelector(keep);
  if (!old || !neu || recordOf(old) !== recordOf(neu) || old.getAttribute('type') !== neu.getAttribute('type')) return false;
  const oldPath = pathTo(container, old);
  const newPath = pathTo(tpl.content, neu);
  if (oldPath.length !== newPath.length || oldPath.some((el, i) => el.tagName !== newPath[i].tagName)) return false;
  let newParent: ParentNode = tpl.content;
  oldPath.forEach((o, i) => {
    const n = newPath[i];
    const kids = [...newParent.childNodes];
    const at = kids.indexOf(n);
    for (const c of [...o.parentNode!.childNodes]) if (c !== o) c.remove();
    o.before(...kids.slice(0, at));
    o.after(...kids.slice(at + 1));
    copyAttributes(o, n);
    if (o instanceof HTMLTextAreaElement) o.defaultValue = (n as HTMLTextAreaElement).defaultValue;
    if (o instanceof HTMLSelectElement) copyChoices(o, n as HTMLSelectElement);
    newParent = n;
  });
  return true;
}

export type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

/**
 * Whether *control* still has the value of its markup. A save must not send such a field: the
 * record can have a newer value, from another user or from a lookup, and a field can show less
 * than the record has. A browser shows a text with 2 lines in 1 line, so a new control does too.
 */
export function isUnchanged(control: Control): boolean {
  if (control instanceof HTMLInputElement && control.type === 'checkbox') return control.checked === control.defaultChecked;
  return control.value === markupValue(control);
}

function markupValue(control: Control): string {
  const fresh = control.cloneNode(true) as Control;
  if (!(control instanceof HTMLSelectElement)) fresh.value = control.defaultValue;
  return fresh.value;
}

/**
 * Whether *input* shows a date that is not complete. It can have the value '', as an empty
 * field does, so a save of it would delete the stored date.
 */
export const isHalfDate = (input: HTMLInputElement): boolean =>
  input.type === 'date' && (input.validity.badInput || isPartOfYear(input.value));

/**
 * The number in the field *input*, or null if it is empty. If the text is not a number,
 * this shows *message* below the field and returns undefined. The text stays.
 */
export function readNumber(input: HTMLInputElement, message: string): number | null | undefined {
  const id = `${input.dataset.k}-error`;
  const parent = input.parentElement!;
  parent.querySelector('.hkl-field-error')?.remove();
  input.removeAttribute('aria-invalid');
  input.removeAttribute('aria-describedby');
  const number = input.dataset.num === 'decimal' ? parseNumber(input.value, input.defaultValue) : parseWhole(input.value);
  // A number field of the browser has the value '' while it shows text that is no number.
  if (number !== undefined && !input.validity.badInput) return number;
  input.setAttribute('aria-invalid', 'true');
  input.setAttribute('aria-describedby', id);
  const note = document.createElement('span');
  note.className = 'hkl-field-error';
  note.id = id;
  note.setAttribute('role', 'alert');
  note.textContent = message;
  input.after(note);
  return undefined;
}

/**
 * The controls in *container* with a change that is not saved: each one in a form, and the
 * text field *active* that has the focus. Any other control saves its change at once.
 */
function unsaved(container: HTMLElement, active: Element | null): Control[] {
  const controls = [...container.querySelectorAll<Control>('input[data-k], textarea[data-k], select[data-k]')];
  return controls.filter((c) => {
    const isText = c instanceof HTMLTextAreaElement || TEXT_TYPES.includes(c.type);
    return (c.form || (isText && c === active)) && c.type !== 'file' && !isUnchanged(c);
  });
}

/**
 * The record that *control* edits: a book id, or a book id and a person id. The text for 1
 * book or person must not go to another one.
 */
export const recordOf = (control: Element): string | undefined => control.closest<HTMLElement>('[data-of]')?.dataset.of;

/**
 * Set *html* into *container* and give the focus back to the same control. A control with an
 * unsaved change keeps it, so a render that a store change or a camera error starts does not
 * remove what the user typed. A field with no change gets the new value, so a later save cannot
 * send the old one. If *keep* is a selector, the element that matches it stays in the page
 * (`replaceKeeping`). If not, the text field or the select that has the focus stays, because a
 * new one loses a date that is not complete, the caret, the text of an input method, and the
 * open list of a select.
 */
export function renderKeepFocus(root: ShadowRoot, container: HTMLElement, html: string, keep?: string): void {
  const focused = root.activeElement as HTMLElement | null;
  const active = focused && container.contains(focused) ? focused : null;
  const key = active?.dataset.k;
  const sel: [number | null, number | null] | null =
    active instanceof HTMLInputElement && ['text', 'search'].includes(active.type) ? [active.selectionStart, active.selectionEnd] : null;
  const changed = unsaved(container, active);
  const find = (k: string) => container.querySelector<HTMLElement>(`[data-k="${CSS.escape(k)}"]`);
  const isField =
    active instanceof HTMLTextAreaElement || active instanceof HTMLSelectElement || (active instanceof HTMLInputElement && TEXT_TYPES.includes(active.type));
  const field = isField ? active : null;
  const typed = field && changed.includes(field) ? field.value : null;
  if (!(keep && replaceKeeping(container, html, keep))) {
    if (field && key && replaceKeeping(container, html, `[data-k="${CSS.escape(key)}"]`)) {
      // A date that is not complete has the value ''.
      const value = typed ?? markupValue(field);
      if (!field.validity.badInput && field.value !== value) field.value = value;
    } else container.innerHTML = html;
  }
  for (const old of changed) {
    const el = find(old.dataset.k!) as Control | null;
    if (!el || el === old || el.type !== old.type || recordOf(el) !== recordOf(old)) continue;
    if (el instanceof HTMLInputElement && el.type === 'checkbox') el.checked = (old as HTMLInputElement).checked;
    else el.value = old.value;
  }
  const el = key ? find(key) : null;
  if (!el || el === active) return;
  el.focus();
  if (sel && el instanceof HTMLInputElement) {
    try {
      el.setSelectionRange(sel[0], sel[1]);
    } catch {
      // Some input types have no selection.
    }
  }
}

/** What a press works on. A select is not here: the focus keeps it, and its list can hide the end of the press. */
const PRESS = 'button, a, summary, label, input';
/** What a press of the space bar works on. */
const SPACE = 'button, summary, input[type="checkbox"], input[type="radio"]';
/** A press with no end, such as one that ends in another window, stops after this. */
const MAX_PRESS_MS = 3000;
/** After a tap with a finger, the `click` comes some milliseconds after `pointerup`. */
const CLICK_MS = 300;

/**
 * A render must wait while the user presses a control in *root*. It replaces the element, and
 * the browser then sends no `click`. The result says if a render must wait. In that case, this
 * calls *render* after the click, or some time after a press with no click.
 */
export function watchPress(root: ShadowRoot, render: () => void): () => boolean {
  let pressed = false;
  let waits = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const endIn = (ms: number) => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      pressed = false;
      if (!waits) return;
      waits = false;
      render();
    }, ms);
  };
  const start = () => {
    pressed = true;
    endIn(MAX_PRESS_MS);
  };
  const release = () => pressed && endIn(CLICK_MS);
  root.addEventListener('pointerdown', (ev) => {
    const target = ev.target as Element;
    // A right click opens a menu, which can hide the end of the press.
    if ((ev as PointerEvent).button) return;
    if (!target.closest(PRESS) || target.closest('select')) return;
    start();
    window.addEventListener('pointerup', release, { once: true });
    window.addEventListener('pointercancel', release, { once: true });
  });
  root.addEventListener('keydown', (ev) => {
    const { key, repeat, target } = ev as KeyboardEvent;
    if (key === ' ' && !repeat && (target as Element).closest(SPACE)) start();
  });
  root.addEventListener('keyup', release);
  root.addEventListener(
    'click',
    () => {
      // The handler of the click can render at once. A render that waited comes after it.
      pressed = false;
      endIn(0);
    },
    true,
  );
  return () => {
    waits ||= pressed;
    return pressed;
  };
}
