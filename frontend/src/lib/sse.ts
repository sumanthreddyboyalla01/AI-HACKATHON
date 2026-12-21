export interface ParsedSseEvent {
  id?: string;
  event: string;
  data: Record<string, unknown>;
}

/**
 * Incremental Server-Sent Events parser safe against split TCP chunks and malformed frames.
 */
export function createSseParser(onEvent: (ev: ParsedSseEvent) => void) {
  let buffer = "";
  let curEvent = "message";
  let curId: string | undefined;
  let curData: string[] = [];

  const flush = () => {
    if (curData.length === 0) {
      curEvent = "message";
      curId = undefined;
      return;
    }
    const raw = curData.join("\n");
    let parsed: Record<string, unknown>;
    try {
      const val = JSON.parse(raw);
      parsed = typeof val === "object" && val !== null ? val : { value: val };
    } catch {
      parsed = { raw };
    }
    onEvent({ id: curId, event: curEvent, data: parsed });
    curEvent = "message";
    curId = undefined;
    curData = [];
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (line === "") {
          flush();
          continue;
        }
        if (line.startsWith(":")) {
          continue; // SSE comment / heartbeat
        }
        if (line.startsWith("event:")) {
          curEvent = line.slice(6).trim() || "message";
        } else if (line.startsWith("id:")) {
          curId = line.slice(3).trim();
        } else if (line.startsWith("data:")) {
          curData.push(line.slice(5).trimStart());
        }
      }
    },
    finish() {
      if (buffer.trim()) {
        this.push("\n");
      }
      flush();
    },
  };
}
