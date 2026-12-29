import { formatDuration, formatValue, parseCustomRequests } from "./format";

describe("formatValue", () => {
  it.each([
    [undefined, "—"],
    [null, "null"],
    ["", '""'],
    [[], "[ ]"],
    [0, "0"],
    [false, "false"],
    [[503, 504], "503, 504"],
    [{ amount: 1500, currency: "USD" }, "1500 USD"],
  ])("renders %j as %s", (value, expected) => {
    expect(formatValue(value)).toBe(expected);
  });
});

describe("parseCustomRequests", () => {
  it("wraps a single object", () => {
    expect(parseCustomRequests('{"request_id": "x"}')).toEqual({
      ok: true,
      requests: [{ request_id: "x" }],
    });
  });

  it("accepts an array of bodies", () => {
    const result = parseCustomRequests('[{"a": 1}, {"b": 2}]');
    expect(result.ok && result.requests).toHaveLength(2);
  });

  it.each([
    ["", "Paste a request body first."],
    ["{oops", "Invalid JSON"],
    ["[1, 2]", "Each request must be a JSON object."],
    ["[]", "The array is empty."],
  ])("rejects %j", (text, message) => {
    const result = parseCustomRequests(text);
    expect(result.ok).toBe(false);
    expect(!result.ok && result.error).toContain(message);
  });
});

describe("formatDuration", () => {
  it("uses ms below a second", () => {
    expect(formatDuration(42)).toBe("42 ms");
    expect(formatDuration(1500)).toBe("1.50 s");
    expect(formatDuration(null)).toBe("—");
  });
});
