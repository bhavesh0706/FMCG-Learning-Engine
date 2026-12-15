import { useCallback, useEffect, useRef, useState } from "react";
import { voiceAnswers } from "../services/feedbackApi";

// "Answer By Voice" on the survey's Questions step: the survey person records the consumer
// answering (all questions, or one question with its own mic button). The server turns the
// recording into answers that fill the form; typing and tapping answers keeps working as before.

const MAX_SECONDS = 10 * 60;
const MIMES = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"];

const pickMime = () =>
  typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported ? MIMES.find((t) => MediaRecorder.isTypeSupported(t)) || "" : "";
const extFor = (mime) => (/mp4/.test(mime) ? "m4a" : /ogg/.test(mime) ? "ogg" : "webm");
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

const errorText = (err) => {
  const d = err?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (err?.code === "ECONNABORTED") return "Listening to the answers took too long. Try a shorter recording.";
  if (!err?.response) return "No connection to the server. Check the internet, or type the answers.";
  return "The recording couldn't be turned into answers. Type the answers, or record again.";
};

/**
 * One recorder for the whole Questions step.
 * onAnswers(answers[], { questionId }) receives [{ question_id, value }].
 */
export function useVoiceAnswers({ productId, onAnswers }) {
  const supported = typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
  const [state, setState] = useState({ phase: "idle", questionId: null, seconds: 0, message: "", tone: "" });
  const rec = useRef(null);
  const onAnswersRef = useRef(onAnswers);
  useEffect(() => { onAnswersRef.current = onAnswers; }, [onAnswers]);

  const release = () => {
    const r = rec.current;
    if (!r) return;
    clearInterval(r.timer);
    r.stream?.getTracks().forEach((t) => t.stop());
  };
  useEffect(() => () => {
    if (rec.current) {
      rec.current.cancelled = true;
      try { rec.current.recorder?.stop(); } catch { /* already stopped */ }
      release();
    }
  }, []);

  const send = useCallback(async (blob, mime, questionId) => {
    setState({ phase: "working", questionId, seconds: 0, message: "", tone: "" });
    try {
      const out = await voiceAnswers(productId, blob, `voice-answer.${extFor(mime)}`, questionId);
      const answers = out?.answers || [];
      const filled = onAnswersRef.current(answers, { questionId }) ?? answers.length;
      const message = out?.heard_nothing ? out.message
        : filled ? `${filled} ${filled === 1 ? "answer" : "answers"} filled from the recording${out?.language ? ` (heard in ${out.language})` : ""}. Check them before continuing.`
        : questionId ? "No answer to this question was heard. Record again, or type the answer."
        : "No answers were heard. Record again, or type or tap the answers.";
      // questionId stays: the message shows under that question (or on the bar for all questions).
      // noAnswer: one question's mic heard nothing for it (the question words its own hint, below)
      setState({ phase: "idle", questionId, seconds: 0, message, tone: filled ? "ok" : "warn",
        noAnswer: Boolean(questionId && !filled && !out?.heard_nothing) });
    } catch (err) {
      setState({ phase: "idle", questionId, seconds: 0, message: errorText(err), tone: "error" });
    }
  }, [productId]);

  const stop = useCallback(() => {
    const r = rec.current;
    if (r?.recorder && r.recorder.state !== "inactive") r.recorder.stop();
  }, []);

  const start = useCallback(async (questionId = null) => {
    if (!supported || !productId) return;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setState({ phase: "idle", questionId: null, seconds: 0, tone: "error",
        message: "The microphone is blocked. Allow it in the browser's site settings, or type the answers." });
      return;
    }
    const mime = pickMime();
    const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    const chunks = [];
    const r = { recorder, stream, chunks, cancelled: false, timer: null };
    rec.current = r;
    recorder.ondataavailable = (e) => { if (e.data?.size) chunks.push(e.data); };
    recorder.onstop = () => {
      release();
      rec.current = null;
      if (r.cancelled) return;
      const type = recorder.mimeType || mime || "audio/webm";
      send(new Blob(chunks, { type }), type, questionId);
    };
    recorder.start(1000);
    const began = Date.now();
    r.timer = setInterval(() => {
      const seconds = Math.floor((Date.now() - began) / 1000);
      if (seconds >= MAX_SECONDS) stop();
      setState((s) => (s.phase === "recording" ? { ...s, seconds } : s));
    }, 500);
    setState({ phase: "recording", questionId, seconds: 0, message: "", tone: "" });
  }, [supported, productId, send, stop]);

  const cancel = useCallback(() => {
    if (rec.current) {
      rec.current.cancelled = true;
      try { rec.current.recorder?.stop(); } catch { /* already stopped */ }
    }
    setState({ phase: "idle", questionId: null, seconds: 0, message: "", tone: "" });
  }, []);

  return { supported, ...state, start, stop, cancel };
}

const MicIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </svg>
);

/** The bar above the questions: record the consumer answering all of them. */
export function VoiceAnswersBar({ voice, disabled }) {
  if (!voice.supported) {
    return <p className="voice-bar is-off muted small">Answer By Voice needs a browser with microphone recording. Type or tap the answers.</p>;
  }
  const busyElsewhere = voice.phase !== "idle" && voice.questionId != null;
  return (
    <div className={`voice-bar${voice.phase === "recording" && voice.questionId == null ? " is-recording" : ""}`} aria-live="polite">
      <span className="voice-bar-icon"><MicIcon /></span>
      <div className="voice-bar-text">
        <strong>Answer By Voice</strong>
        <span>
          {voice.phase === "recording" && voice.questionId == null
            ? `Recording ${clock(voice.seconds)}: ask the questions and let the consumer answer, then click Stop.`
            : voice.phase === "working" && voice.questionId == null
            ? "Listening to the recording and filling in the answers…"
            : "Record the consumer answering, and the answers fill in for you. You can still type or tap any answer."}
        </span>
        {voice.message && voice.questionId == null && voice.phase === "idle" && (
          <span className={`voice-bar-msg is-${voice.tone}`}>{voice.message}</span>
        )}
      </div>
      {voice.phase === "recording" && voice.questionId == null ? (
        <span className="voice-bar-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={voice.cancel}>Cancel</button>
          <button type="button" className="btn btn-danger btn-sm" onClick={voice.stop}>■ Stop</button>
        </span>
      ) : voice.phase === "working" && voice.questionId == null ? (
        <span className="voice-spinner" aria-hidden="true" />
      ) : (
        <button type="button" className="btn btn-primary btn-sm voice-start" disabled={disabled || busyElsewhere || voice.phase !== "idle"}
          onClick={() => voice.start(null)}>
          <MicIcon /> Record Answers
        </button>
      )}
    </div>
  );
}

/** The small mic on one question: record just that answer. */
export function QuestionMic({ voice, question, disabled }) {
  if (!voice.supported) return null;
  const mine = voice.questionId === question.id;
  if (mine && voice.phase === "recording") {
    return (
      <button type="button" className="q-mic is-recording" onClick={voice.stop} title="Stop and fill the answer" aria-label="Stop recording this answer">
        <span className="q-mic-dot" aria-hidden="true" /> {clock(voice.seconds)} · Stop
      </button>
    );
  }
  if (mine && voice.phase === "working") {
    return <span className="q-mic is-working" role="status"><span className="voice-spinner" aria-hidden="true" /> Listening…</span>;
  }
  return (
    <button type="button" className="q-mic" disabled={disabled || voice.phase !== "idle"} onClick={() => voice.start(question.id)}
      title="Record the consumer's answer to this question" aria-label={`Answer question by voice: ${question.text}`}>
      <MicIcon />
    </button>
  );
}

/** The result line under one question after its own recording. */
// Questions answered by tapping (not by typing): the "no answer heard" hint says "choose".
const TAPPED = ["rating", "yes_no", "single_choice", "multiple_choice", "preference"];

export function QuestionMicMessage({ voice, question, answered = false }) {
  if (voice.phase !== "idle" || !voice.message || voice.questionId !== question.id) return null;
  if (voice.noAnswer) {
    if (answered) return null; // answered by hand since: the hint has done its job
    const how = TAPPED.includes(question.question_type) ? "choose the answer" : "type the answer";
    return <span className={`voice-q-msg is-${voice.tone}`}>No answer to this question was heard. Record again, or {how}.</span>;
  }
  return <span className={`voice-q-msg is-${voice.tone}`}>{voice.message}</span>;
}
