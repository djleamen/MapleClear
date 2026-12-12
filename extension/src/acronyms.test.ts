// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';

import { ACRONYM_CLASS, wrapAcronyms } from './acronyms';

describe('wrapAcronyms', () => {
  beforeEach(() => {
    document.body.innerHTML = '';
  });

  it('wraps acronyms in prose and keeps the surrounding text', () => {
    document.body.innerHTML = '<p>Apply to the CRA for EI benefits.</p>';

    expect(wrapAcronyms(document.body)).toBe(2);

    const spans = document.querySelectorAll(`.${ACRONYM_CLASS}`);
    expect(Array.from(spans, (s) => (s as HTMLElement).dataset.acronym)).toEqual(['CRA', 'EI']);
    expect(document.querySelector('p')?.textContent).toBe('Apply to the CRA for EI benefits.');
  });

  it('leaves script, style, form and code text untouched', () => {
    document.body.innerHTML = [
      '<style>.CRA { color: red }</style>',
      '<script type="application/json">{"agency":"CRA"}</script>',
      '<textarea>Ask the CRA</textarea>',
      '<select><option>GST</option></select>',
      '<code>HTTP</code>',
      '<div contenteditable="true">RCMP</div>',
      '<p>See the CRA site.</p>',
    ].join('');

    expect(wrapAcronyms(document.body)).toBe(1);

    expect(document.querySelector('style')?.childNodes).toHaveLength(1);
    expect(document.querySelector('style')?.firstChild?.nodeType).toBe(Node.TEXT_NODE);
    expect(JSON.parse(document.querySelector('script')?.textContent ?? '')).toEqual({ agency: 'CRA' });
    expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toBe('Ask the CRA');
    expect(document.querySelector('option')?.children).toHaveLength(0);
    expect(document.querySelector('code')?.children).toHaveLength(0);
    expect(document.querySelector('[contenteditable]')?.children).toHaveLength(0);
  });

  it('does not nest spans when run twice over the same content', () => {
    document.body.innerHTML = '<p>The GST and HST apply.</p>';

    wrapAcronyms(document.body);
    expect(wrapAcronyms(document.body)).toBe(0);

    expect(document.querySelectorAll(`.${ACRONYM_CLASS} .${ACRONYM_CLASS}`)).toHaveLength(0);
    expect(document.querySelectorAll(`.${ACRONYM_CLASS}`)).toHaveLength(2);
  });

  it('never parses page text as HTML', () => {
    const p = document.createElement('p');
    p.textContent = '<img src=x onerror=alert(1)> CRA';
    document.body.appendChild(p);

    wrapAcronyms(document.body);

    expect(document.querySelector('img')).toBeNull();
    expect(p.textContent).toBe('<img src=x onerror=alert(1)> CRA');
  });
});
