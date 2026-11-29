import { pyComment, pyNumber, pyString } from '../model/pycode';

describe('pyString', () => {
  it('keeps a quote, a backslash and a line break inside the literal', () => {
    expect(pyString('sleep hours')).toBe('"sleep hours"');
    expect(pyString('say "hi"')).toBe('"say \\"hi\\""');
    expect(pyString('a\\b')).toBe('"a\\\\b"');
    expect(pyString('two\nlines')).toBe('"two\\nlines"');
  });

  it('cannot close the literal and run code', () => {
    const name = 'sleep", "pain"]].corr(); __import__("os").system("id"); x[["';
    const literal = pyString(name);
    // One literal: every quote inside it is escaped.
    expect(literal.slice(1, -1)).not.toMatch(/(^|[^\\])"/);
    expect(JSON.parse(literal)).toBe(name);
  });
});

describe('pyNumber', () => {
  it('writes a number at full precision', () => {
    expect(pyNumber(0.0012)).toBe('0.0012');
    expect(pyNumber(0.0048)).toBe('0.0048');
    expect(pyNumber(1e-7)).toBe('1e-7');
    expect(pyNumber(42)).toBe('42');
    expect(pyNumber(-3.25)).toBe('-3.25');
    expect(Number(pyNumber(0.1 + 0.2))).toBe(0.1 + 0.2);
  });

  it('writes the numbers that Python has no literal for', () => {
    expect(pyNumber(NaN)).toBe('float("nan")');
    expect(pyNumber(Infinity)).toBe('float("inf")');
    expect(pyNumber(-Infinity)).toBe('-float("inf")');
  });
});

describe('pyComment', () => {
  it('keeps each line of a text in the comment', () => {
    expect(pyComment('Is arm A\nhigher?')).toBe('# Is arm A\n# higher?');
    expect(pyComment('a\r\nb\rc')).toBe('# a\n# b\n# c');
    // Python reads no null byte in its source.
    expect(pyComment('x\u0000y')).toBe('# x y');
  });

  it('writes the line separators that IPython splits a cell at as spaces', () => {
    // Python reads them inside one line, and IPython ends a line there.
    const separators = String.fromCharCode(0x2028, 0x2029, 0x85);
    expect(pyComment(`x${separators}!touch MARKER`)).toBe(
      '# x   !touch MARKER'
    );
  });
});
