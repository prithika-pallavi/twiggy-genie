import { useCallback, useEffect, useRef, useState } from "react";

// Speech in and out, using what the browser already has. Our server only ever sees the finished sentence.

interface Recogniser {
  lang: string;
  interimResults: boolean;
  onresult: (e: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void;
  onerror: (e: { error: string }) => void;
  onend: () => void;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type VoiceWindow = typeof window & { SpeechRecognition?: new () => Recogniser; webkitSpeechRecognition?: new () => Recogniser };

export type VoiceLanguage = "en-IN" | "hi-IN";

const PROBLEMS: Record<string, string> = {
  "not-allowed": "Allow the microphone in your browser to order by voice.",
  "service-not-allowed": "This browser doesn't allow voice here. Try Chrome or Edge, or type your order.",
  "audio-capture": "No microphone was found. Connect one, or type your order.",
  "no-speech": "I didn't hear anything. Tap the mic and try again.",
  "language-not-supported": "This browser can't listen in that language. Try the other one.",
  network: "The browser's speech service can't be reached. Type your order instead.",
};

export function useVoice(onHeard: (text: string) => void) {
  const Recognition = (window as VoiceWindow).SpeechRecognition ?? (window as VoiceWindow).webkitSpeechRecognition;
  const [listening, setListening] = useState(false);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState("");
  const [language, setLanguage] = useState<VoiceLanguage>("en-IN");
  // Not chosen yet means: talk back once the person has talked to us.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const [hasSpoken, setHasSpoken] = useState(false);
  const speaks = chosen ?? hasSpoken;
  const active = useRef<Recogniser | null>(null);

  const listen = useCallback(() => {
    setProblem("");
    if (!Recognition) return setProblem("This browser can't listen. Voice works in Chrome, Edge and Safari.");
    if (active.current) return active.current.stop();
    window.speechSynthesis?.cancel(); // do not listen to ourselves
    const recogniser = new Recognition();
    let heard = "";
    recogniser.lang = language;
    recogniser.interimResults = true;
    recogniser.onresult = (e) => {
      heard = Array.from(e.results, (r) => r[0].transcript.trim()).join(" ");
      setDraft(heard);
    };
    recogniser.onerror = (e) => {
      if (e.error !== "aborted") setProblem(PROBLEMS[e.error] ?? "Voice isn't working right now. Type your order instead.");
    };
    recogniser.onend = () => {
      active.current = null;
      setListening(false);
      setDraft("");
      if (!heard.trim()) return;
      setHasSpoken(true);
      onHeard(heard.trim());
    };
    try {
      recogniser.start();
    } catch {
      return setProblem("Voice isn't working right now. Type your order instead.");
    }
    active.current = recogniser;
    setListening(true);
  }, [Recognition, language, onHeard]);

  const say = useCallback(
    (text: string) => {
      if (!speaks || !window.speechSynthesis || !text) return;
      window.speechSynthesis.cancel();
      const speech = new SpeechSynthesisUtterance(text.replace(/₹\s?(\d+(?:,\d+)*)/g, "$1 rupees"));
      const wanted = /[\u0900-\u097F]/.test(text) ? "hi-IN" : "en-IN";
      speech.lang = wanted;
      speech.voice = window.speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === wanted) ?? null;
      window.speechSynthesis.speak(speech);
    },
    [speaks],
  );

  useEffect(
    () => () => {
      active.current?.abort();
      window.speechSynthesis?.cancel();
    },
    [],
  );

  const toggleSpeech = () => {
    window.speechSynthesis?.cancel();
    setChosen(!speaks);
  };
  return { listening, draft, problem, language, setLanguage, speaks, toggleSpeech, listen, say };
}
