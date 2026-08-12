"use client"; // tells Next.js this component runs in the browser, not on server

import { useState, useRef } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";

// the shape of each trace event your backend sends
type TraceEvent = {
  type: string;
  node?: string;   // present on node_start
  tool?: string;   // present on tool_start / tool_end
  content?: string; // present on token
  message?: string; // present on error
};

export default function Home() {
  const [question, setQuestion] = useState<string>("");
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [answer, setAnswer] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);

  // useRef stores the AbortController so we can cancel the stream
  // useRef doesn't cause re-renders when it changes — perfect for this
  const abortRef = useRef<AbortController | null>(null);

  const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

  const runQuery = async () => {
    if (!question.trim() || loading) return;

    // reset everything before new query
    setTrace([]);
    setAnswer("");
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    await fetchEventSource(`${API_URL}/api/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal: controller.signal,

      onmessage(ev) {
      if (!ev.data) return; // skip empty/heartbeat messages

      let data: TraceEvent;
      try {
        data = JSON.parse(ev.data);
      } catch (err) {
        console.warn("Skipping non-JSON SSE message:", ev.data);
        return;
      }

      if (data.type === "token") {
        setAnswer((prev) => prev + (data.content ?? ""));
      } else if (
        data.type === "node_start" ||
        data.type === "tool_start" ||
        data.type === "tool_end"
      ) {
        setTrace((prev) => [...prev, data]);
      } else if (data.type === "done") {
        setLoading(false);
      } else if (data.type === "error") {
        setAnswer((prev) => prev + `\n\n[Error: ${data.message}]`);
        setLoading(false);
      }
    },

      onerror(err) {
        setLoading(false);
        throw err; // stops fetchEventSource from auto-retrying
      },
    });
  };

  return (
    <main className="min-h-screen bg-[#0A0A0F] text-slate-200 p-8">
      <h1 className="text-2xl font-bold mb-6 text-emerald-400 font-mono">
        RepoSense
      </h1>

      {/* input row */}
      <div className="flex gap-2 mb-6">
        <input
          className="flex-1 bg-[#1C1C2E] border border-[#2D2D4E] rounded-lg px-4 py-2 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-emerald-400 transition-colors"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && runQuery()}
          placeholder="Ask about a repo..."
        />
        <button
          onClick={runQuery}
          disabled={loading}
          className="bg-emerald-400 text-black font-semibold px-5 py-2 rounded-lg disabled:opacity-40 hover:bg-emerald-300 transition-colors"
        >
          {loading ? "Thinking..." : "Ask"}
        </button>
      </div>

      {/* two column layout — we'll replace these divs with real components next */}
      <div className="flex gap-6">
        {/* trace panel placeholder */}
        <div className="w-64 shrink-0 bg-[#1C1C2E] rounded-xl p-4 text-sm text-slate-400">
          {trace.length === 0 && <p className="text-slate-600">Agent trace will appear here...</p>}
          {trace.map((t, i) => (
            <div key={i} className="mb-1">
              {t.type === "node_start" && `→ ${t.node}`}
              {t.type === "tool_start" && `  🔧 ${t.tool}`}
              {t.type === "tool_end" && `  ✓ ${t.tool}`}
            </div>
          ))}
        </div>

        {/* answer box placeholder */}
        <div className="flex-1 bg-[#1C1C2E] rounded-xl p-4 min-h-48 font-mono text-sm text-slate-300 whitespace-pre-wrap">
          {answer || <span className="text-slate-600">Answer will stream here...</span>}
          {loading && <span className="animate-pulse text-emerald-400">█</span>}
        </div>
      </div>
    </main>
  );
}