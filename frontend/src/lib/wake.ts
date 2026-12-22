// Wake-word matching over speech transcripts (pure, unit-testable).
// Whisper often mishears "Jarvis" with non-native accents (jarves, jarwis,
// jervis…), so accept a small variant list plus edit-distance <=2 tokens
// near the start of the utterance. "service" is deliberately NOT a variant
// (too common a word — false positives).

const VARIANTS = new Set([
  'jarvis', 'jarves', 'jarwis', 'jervis', 'jarviss', 'jarvison', 'jarv',
  'jarvis\'', 'jarvies', 'jarvis.', 'jarvis,',
]);

export function editDistance(a: string, b: string): number {
  const m = a.length; const n = b.length;
  if (!m) return n; if (!n) return m;
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i++) {
    const cur = [i];
    for (let j = 1; j <= n; j++) {
      cur[j] = Math.min(
        prev[j] + 1,
        cur[j - 1] + 1,
        prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1),
      );
    }
    prev = cur;
  }
  return prev[n];
}

function isWakeToken(token: string, wake: string): boolean {
  const t = token.toLowerCase().replace(/[^a-z']/g, '');
  const w = wake.toLowerCase().replace(/[^a-z']/g, '');
  if (!t) return false;
  if (t === w) return true;
  if (w === 'jarvis' && VARIANTS.has(t)) return true;
  // Fuzzy only for reasonably long wake words and similar-length tokens,
  // so short words ("open", "play") never match.
  return w.length >= 5 && Math.abs(t.length - w.length) <= 2 && editDistance(t, w) <= 2;
}

/** If the transcript contains the wake word (exact or fuzzy) within the
 *  first 3 tokens, return the command text after it (may be ''). Else null. */
export function stripWakeWord(text: string, wake = 'Jarvis'): string | null {
  const tokens = text.trim().split(/\s+/).filter(Boolean);
  const scan = Math.min(tokens.length, 3);
  for (let i = 0; i < scan; i++) {
    if (isWakeToken(tokens[i], wake)) {
      return tokens.slice(i + 1).join(' ').replace(/^[\s,.:;!\-]+/, '').trim();
    }
  }
  return null;
}
