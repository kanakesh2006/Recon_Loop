import { useEffect, useRef, useState } from "react";

// The Web Speech API is not in TypeScript's DOM library; this is the part used here.
interface Recognition {
  interimResults: boolean;
  lang: string;
  onresult: ((event: { results: SpeechRecognitionResultList }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type RecognitionConstructor = new () => Recognition;

function recognitionConstructor(): RecognitionConstructor | undefined {
  const scope = window as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition;
}

/** Voice dictation where the browser supports it. */
export function useSpeechInput(onTranscript: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = useRef<Recognition | null>(null);

  useEffect(() => () => active.current?.abort(), []);

  const start = () => {
    const Constructor = recognitionConstructor();
    if (!Constructor) return;
    const recognition = new Constructor();
    recognition.interimResults = true;
    recognition.lang = navigator.language;
    recognition.onresult = ({ results }) =>
      onTranscript(Array.from(results, (result) => result[0].transcript).join(""));
    recognition.onerror = ({ error: code }) => {
      if (code === "aborted") return;
      setError(
        code === "not-allowed" ? "Microphone access was blocked." : "Voice input did not work.",
      );
    };
    recognition.onend = () => setListening(false);
    active.current = recognition;
    setError(null);
    setListening(true);
    recognition.start();
  };

  const stop = () => active.current?.stop();

  return { supported: recognitionConstructor() !== undefined, listening, error, start, stop };
}
