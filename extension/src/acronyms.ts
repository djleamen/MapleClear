/**
 * Acronym highlighting for page text.
 *
 * Kept free of extension APIs so it can be unit-tested with a DOM shim.
 */

export const ACRONYM_CLASS = 'mapleclear-acronym';

const ACRONYM_PATTERN = /\b[A-Z]{2,}\b/g;

/**
 * Text under these elements is not prose a reader sees, or it is text whose
 * structure the page depends on. Wrapping it in spans would break it: a span
 * inside <style> or <script type="application/json"> removes that text from
 * the stylesheet or data block, and a span inside <textarea> or <option>
 * changes the form value. MapleClear's own UI and already-wrapped acronyms
 * are skipped so a second pass doesn't nest spans.
 */
const SKIP_SELECTOR = [
  'script', 'style', 'noscript', 'template', 'textarea', 'select', 'option',
  'code', 'pre', 'kbd', 'samp', 'svg', 'math', '[contenteditable]',
  `.${ACRONYM_CLASS}`, '.mapleclear-tooltip', '#mapleclear-panel',
].join(',');

/**
 * Return the text nodes under ``root`` that hold visible prose.
 */
export function collectProseTextNodes(root: Element): Text[] {
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node: Node): number {
      const parent = node.parentElement;
      if (!parent || parent.closest(SKIP_SELECTOR)) {
        return NodeFilter.FILTER_REJECT;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });

  const nodes: Text[] = [];
  let node: Node | null;
  while ((node = walker.nextNode())) {
    nodes.push(node as Text);
  }
  return nodes;
}

/**
 * Wrap each all-caps acronym under ``root`` in a hoverable span.
 *
 * Builds DOM nodes directly, so page text is never parsed as HTML.
 *
 * @returns the number of acronyms wrapped
 */
export function wrapAcronyms(root: Element, title = 'Hover for definition'): number {
  const doc = root.ownerDocument;
  let wrapped = 0;

  for (const node of collectProseTextNodes(root)) {
    const text = node.data;
    const matches = Array.from(text.matchAll(ACRONYM_PATTERN));
    if (matches.length === 0) {
      continue;
    }

    const fragment = doc.createDocumentFragment();
    let lastIndex = 0;
    for (const match of matches) {
      const acronym = match[0];
      const index = match.index ?? 0;
      if (index > lastIndex) {
        fragment.appendChild(doc.createTextNode(text.slice(lastIndex, index)));
      }
      const span = doc.createElement('span');
      span.className = ACRONYM_CLASS;
      span.dataset.acronym = acronym;
      span.title = title;
      span.textContent = acronym;
      fragment.appendChild(span);
      lastIndex = index + acronym.length;
      wrapped += 1;
    }
    if (lastIndex < text.length) {
      fragment.appendChild(doc.createTextNode(text.slice(lastIndex)));
    }
    node.replaceWith(fragment);
  }

  return wrapped;
}
