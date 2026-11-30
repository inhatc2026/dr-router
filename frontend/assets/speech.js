"use strict";
// 브라우저의 음성 인식만 사용한다. 음성 파일 저장·업로드나 자동 채팅 전송은 하지 않는다.
window.DrRouter.setupSpeechInput = function ({ input, button, status, onChange, onActiveChange }) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const supported = typeof Recognition === "function" && window.isSecureContext;
  let session = null;
  let busy = false;

  function controls() {
    button.disabled = !supported || busy || !!session?.stopping;
    button.textContent = session ? "음성 입력 중지" : "음성 입력";
    button.setAttribute("aria-pressed", String(!!session));
    input.readOnly = !!session;
    onActiveChange(!!session);
  }
  function finish(current, message, abort = false) {
    if (session !== current) return;
    session = null; // abort 후 늦게 도착한 result/end가 새 입력을 덮어쓰지 않도록 먼저 무효화
    clearTimeout(current.timer);
    if (abort) { try { current.recognition.abort(); } catch { /* 이미 종료됨 */ } }
    status.textContent = message;
    controls();
  }
  function cancel() {
    if (session) finish(session, "음성 입력을 종료했습니다. 입력한 내용은 직접 수정할 수 있습니다.", true);
  }
  const errorMessages = {
    "not-allowed": "마이크 사용이 허용되지 않았습니다. 브라우저 권한을 확인하거나 직접 입력해 주세요.",
    "service-not-allowed": "이 브라우저에서 음성 인식 서비스를 사용할 수 없습니다. 직접 입력해 주세요.",
    "audio-capture": "마이크를 찾을 수 없습니다. 마이크 연결을 확인하거나 직접 입력해 주세요.",
    "no-speech": "음성을 듣지 못했습니다. 다시 시도하거나 직접 입력해 주세요.",
    network: "음성 인식 서비스에 연결하지 못했습니다. 인터넷 연결을 확인하거나 직접 입력해 주세요.",
    "language-not-supported": "한국어 음성 인식을 사용할 수 없습니다. 직접 입력해 주세요.",
    aborted: "음성 입력을 종료했습니다. 입력한 내용을 확인해 주세요.",
  };
  button.addEventListener("click", () => {
    if (!supported || busy) return;
    if (session) {
      if (session.stopping) return;
      session.stopping = true;
      const current = session;
      status.textContent = "음성 인식을 마무리하고 있습니다…";
      controls();
      clearTimeout(current.timer);
      current.timer = setTimeout(() => finish(current, "음성 입력을 종료했습니다. 입력한 내용을 확인해 주세요.", true), 3000);
      try { current.recognition.stop(); }
      catch { finish(current, "음성 입력을 종료했습니다. 입력한 내용을 확인해 주세요.", true); }
      return;
    }
    let recognition;
    try { recognition = new Recognition(); }
    catch { status.textContent = "음성 입력을 시작할 수 없습니다. 직접 입력해 주세요."; return; }
    const current = { recognition, base: input.value, final: "", timer: null, stopping: false };
    session = current;
    recognition.lang = "ko-KR";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.onstart = () => {
      if (session === current && !current.stopping) status.textContent = "듣고 있습니다. 증상을 말씀해 주세요.";
    };
    recognition.onresult = event => {
      if (session !== current) return;
      const final = [], interim = [];
      for (const result of Array.from(event.results)) {
        const text = result[0]?.transcript?.trim();
        if (text) (result.isFinal ? final : interim).push(text);
      }
      current.final = final.join(" ");
      input.value = current.base + (current.base && current.final && !/\s$/.test(current.base) ? " " : "") + current.final;
      onChange(); // 500자 제한은 기존 전송 검증을 사용하고 인식 결과를 임의로 자르지 않는다.
      status.textContent = interim.length ? `인식 중: ${interim.join(" ")}` : "인식한 내용을 입력창에 넣었습니다. 내용을 확인해 주세요.";
    };
    recognition.onerror = event => finish(current, errorMessages[event.error] || "음성 인식에 실패했습니다. 다시 시도하거나 직접 입력해 주세요.", true);
    recognition.onend = () => finish(current, current.final
      ? "음성 입력이 끝났습니다. 내용을 확인·수정한 뒤 전송해 주세요."
      : "인식된 음성이 없습니다. 다시 시도하거나 직접 입력해 주세요.");
    current.timer = setTimeout(() => finish(current, "음성 입력 시간이 끝났습니다. 입력한 내용을 확인하거나 다시 시도해 주세요.", true), 30000);
    status.textContent = "마이크를 준비하고 있습니다. 권한 요청이 나오면 허용해 주세요.";
    controls();
    try { recognition.start(); }
    catch { finish(current, "음성 입력을 시작할 수 없습니다. 브라우저·마이크 권한을 확인하거나 직접 입력해 주세요.", true); }
  });
  window.addEventListener("pagehide", cancel);
  document.addEventListener("visibilitychange", () => { if (document.hidden) cancel(); });
  if (!supported) status.textContent = window.isSecureContext
    ? "이 브라우저는 음성 입력을 지원하지 않습니다. 직접 입력해 주세요."
    : "음성 입력은 HTTPS 또는 localhost에서 사용할 수 있습니다. 지금은 직접 입력해 주세요.";
  controls();
  return { get active() { return !!session; }, cancel, setBusy(value) { busy = value; if (busy) cancel(); controls(); } };
};
