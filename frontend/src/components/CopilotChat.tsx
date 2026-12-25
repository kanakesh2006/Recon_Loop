import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { sendChatMessage } from "../api";
import { useSpeechInput } from "../hooks/useSpeechInput";

interface ChatMessage {
  id: number;
  role: "user" | "copilot" | "error";
  content: string;
}

const WELCOME: ChatMessage = {
  id: 0,
  role: "copilot",
  content: "Ask about any order, exception, fee calculation or reconciliation policy.",
};

const BUBBLES = {
  user: "ml-auto whitespace-pre-wrap bg-primary text-on-primary",
  copilot: "border border-line bg-field",
  error: "border border-danger/40 bg-danger-soft text-danger",
};

// Whoever knows this id can continue the conversation, so it must be unguessable.
const newSessionId = () =>
  Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(36)).join("-");

// Answers can quote uploaded data. An image or link in one could be planted there to
// leak the conversation to another site, so neither is ever rendered.
const BLOCKED_ELEMENTS = ["img", "a"];

interface CopilotChatProps {
  input: string;
  onInputChange: (value: string) => void;
}

export default function CopilotChat({ input, onInputChange }: CopilotChatProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([WELCOME]);
  const [pending, setPending] = useState(false);
  const [sessionId] = useState(newSessionId);
  const speech = useSpeechInput(onInputChange);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, pending]);

  const append = (role: ChatMessage["role"], content: string) =>
    setMessages((previous) => [...previous, { id: previous.length, role, content }]);

  const send = async () => {
    const question = input.trim();
    if (!question || pending) return;
    if (speech.listening) speech.stop();
    onInputChange("");
    append("user", question);
    setPending(true);
    try {
      append("copilot", await sendChatMessage(question, sessionId));
    } catch (err) {
      append("error", (err as Error).message);
    } finally {
      setPending(false);
      inputRef.current?.focus();
    }
  };

  return (
    <section
      aria-label="Settlement copilot"
      className="flex h-full flex-col overflow-hidden rounded-xl border border-line bg-panel"
    >
      <div className="border-b border-line px-5 py-4">
        <h2 className="font-bold">Settlement copilot</h2>
        <p className="text-xs text-muted">Answers from your transactions and policies</p>
      </div>

      <div ref={scrollRef} role="log" className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        {messages.map(({ id, role, content }) => (
          <div
            key={id}
            className={`w-fit max-w-[90%] rounded-lg px-3.5 py-2.5 text-sm leading-relaxed ${BUBBLES[role]}`}
          >
            {role === "copilot" ? (
              <div className="markdown">
                <Markdown
                  remarkPlugins={[remarkGfm]}
                  disallowedElements={BLOCKED_ELEMENTS}
                  unwrapDisallowed
                >
                  {content}
                </Markdown>
              </div>
            ) : (
              content
            )}
          </div>
        ))}
        {pending && (
          <div className="flex w-fit items-center gap-1.5 rounded-lg border border-line bg-field px-3.5 py-3">
            {[0, 150, 300].map((delay) => (
              <span
                key={delay}
                className="h-2 w-2 animate-typing rounded-full bg-accent"
                style={{ animationDelay: `${delay}ms` }}
              />
            ))}
            <span className="sr-only">Copilot is thinking</span>
          </div>
        )}
      </div>

      <form
        className="flex flex-wrap items-center gap-2 border-t border-line p-3"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        {speech.supported && (
          <button
            type="button"
            onClick={speech.listening ? speech.stop : speech.start}
            aria-pressed={speech.listening}
            aria-label="Dictate with voice"
            title="Dictate with voice"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-line transition-colors hover:border-accent aria-pressed:bg-danger-soft aria-pressed:text-danger"
          >
            <svg
              className="h-[18px] w-[18px]"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
              <path d="M19 10v2a7 7 0 0 1-14 0v-2m7 9v3" />
            </svg>
          </button>
        )}
        <input
          ref={inputRef}
          className="field min-w-0 flex-1"
          value={input}
          maxLength={2000}
          onChange={(event) => onInputChange(event.target.value)}
          placeholder={speech.listening ? "Listening…" : "Ask a question"}
          aria-label="Question for the copilot"
        />
        <button type="submit" className="btn-primary" disabled={pending || !input.trim()}>
          Send
        </button>
        {speech.error && (
          <p role="alert" className="w-full text-xs text-danger">
            {speech.error}
          </p>
        )}
      </form>
    </section>
  );
}
