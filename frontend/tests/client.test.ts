import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createSseParser,
  normalizeChatError,
  streamChat,
  postChat,
} from "../src/api/client";
import type { StreamEvent } from "../src/api/types";

function sseResponse(chunks: string[], init: ResponseInit = { status: 200 }): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, {
    headers: { "Content-Type": "text/event-stream" },
    ...init,
  });
}

describe("createSseParser", () => {
  it("parses events split across chunks and ignores comments/heartbeats", () => {
    const events: StreamEvent[] = [];
    const parser = createSseParser((event) => events.push(event));
    parser.push('data: {"type":"del');
    parser.push('ta","text":"Bonjour"}\n\ndata: {"type":"tool","name":"query"}\n\n');
    parser.push('data: {"type":"heartbeat"}\n\ndata: {"type":"done","reply":"Bonjour","tool_calls":[],"citations":[],"charts":[]}\n\n');
    parser.flush();
    expect(events.map((event) => event.type)).toEqual(["delta", "tool", "heartbeat", "done"]);
    expect(events[0]).toEqual({ type: "delta", text: "Bonjour" });
  });

  it("handles CRLF, multi-line data and malformed frames without throwing", () => {
    const events: StreamEvent[] = [];
    const parser = createSseParser((event) => events.push(event));
    parser.push("data: not-json\r\n\r\n");
    parser.push('event: message\r\ndata: {"type":"done",\r\ndata: "reply":"ok"}\r\n\r\n');
    expect(events).toEqual([{ type: "done", reply: "ok" }]);
  });
});

describe("streamChat", () => {
  it("posts to /agent/chat/stream and forwards parsed events", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      sseResponse([
        'data: {"type":"delta","text":"Salut"}\n\n',
        'data: {"type":"done","reply":"Salut","tool_calls":[],"citations":[],"charts":[]}\n\n',
      ]),
    );
    vi.stubGlobal("fetch", fetchMock);
    const events: StreamEvent[] = [];
    await streamChat({ message: "Bonjour", history: [] }, (event) => events.push(event));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/agent/chat/stream");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ message: "Bonjour", history: [] });
    expect(events.map((event) => event.type)).toEqual(["delta", "done"]);
    vi.unstubAllGlobals();
  });

  it("turns a 429 with Retry-After into a structured ApiError", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({ detail: { code: "rate_limited", message: "slow down", request_id: "req-1" } }),
        {
          status: 429,
          headers: { "Content-Type": "application/json", "Retry-After": "12" },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    let caught: unknown;
    try {
      await streamChat({ message: "x" }, () => {});
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(ApiError);
    const info = normalizeChatError(caught);
    expect(info).toMatchObject({
      code: "rate_limited",
      status: 429,
      requestId: "req-1",
      retryAfter: 12,
    });
    vi.unstubAllGlobals();
  });

  it("parses FastAPI validation arrays as invalid_request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: [{ loc: ["body", "message"], msg: "too long" }] }), {
        status: 422,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await expect(postChat({ message: "" })).rejects.toMatchObject({
      status: 422,
      code: "invalid_request",
    });
    vi.unstubAllGlobals();
  });

  it("normalizes aborts and network failures", () => {
    expect(normalizeChatError(new DOMException("aborted", "AbortError")).code).toBe("aborted");
    expect(normalizeChatError(new TypeError("Failed to fetch")).code).toBe("network");
    expect(normalizeChatError("boom")).toEqual({ code: "unknown", status: 0, message: "boom" });
  });
});
