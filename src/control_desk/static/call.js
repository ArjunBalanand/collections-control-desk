// Runs the call page, for text and for voice. The page itself is templates/call.html.

const page = document.getElementById("call");
const address = "/calls/" + page.dataset.call;
const problem = document.getElementById("problem");

const status = () => document.getElementById("live").dataset.status;
const wait = milliseconds => new Promise(done => setTimeout(done, milliseconds));

function show(html) {
  // Nothing new: leave the page alone, so that scrolling and selecting text keep working.
  if (html === show.last) return;
  show.last = html;
  // Keep opened details open, because the whole block is about to be replaced.
  const open = [...document.querySelectorAll("#steps details")].map(d => d.open);
  document.getElementById("live").outerHTML = html;
  document.querySelectorAll("#steps details").forEach((d, i) => { d.open = open[i] || false; });
  for (const id of ["chat", "steps"]) {
    const box = document.getElementById(id);
    box.scrollTop = box.scrollHeight;
  }
}

async function refresh() {
  const live = await fetch(address + "/live").catch(() => null);
  if (live && live.ok && !live.redirected) show(await live.text());
}

if (document.getElementById("say")) startText();
if (document.getElementById("talk")) startVoice();

// ---- Text: send one line, and show the steps while the agent works on a reply ----

function startText() {
  const box = document.getElementById("text"), send = document.getElementById("send");
  document.getElementById("hints").addEventListener("click", event => {
    if (event.target.tagName === "BUTTON") { box.value = event.target.textContent; box.focus(); }
  });
  document.getElementById("say").addEventListener("submit", async event => {
    event.preventDefault();
    const text = box.value.trim();
    if (!text || send.disabled) return;
    send.disabled = true; send.textContent = "Agent is replying"; problem.textContent = ""; box.value = "";
    let waiting = true;
    (async () => { while (waiting) { await wait(500); if (waiting) await refresh(); } })();
    try {
      const answer = await fetch(address + "/say", { method: "POST", body: new URLSearchParams({ text }) });
      waiting = false;
      if (!answer.ok) throw new Error((await answer.json()).detail);
      show(await answer.text());
      // The agent may have ended the call, for example at closing time.
      if (status() !== "active") location.reload();
    } catch (error) {
      waiting = false;
      box.value = text;  // give the words back, so they can be sent again
      problem.textContent = "That was not sent. " + (error.message || "Check your connection and try again.");
    }
    send.disabled = false; send.textContent = "Send"; box.focus();
  });
}

// ---- Voice: Sarvam's code carries the sound, and we save and show what was said ----

function startVoice() {
  const talk = document.getElementById("talk"), state = document.getElementById("state");
  const light = document.getElementById("light");
  const LABELS = { connecting: "Connecting", listening: "Listening to you", speaking: "The agent is speaking" };
  let agent = null, finished = false, endedBySarvam = false;
  let soundEnds = 0;  // when the speech we have received so far will finish playing
  let saving = Promise.resolve();  // lines are saved one after another, so they stay in order

  // The desk decides when a call is over. This also covers a kill switch pressed on another screen.
  async function finish(dropped) {
    if (finished) return;
    finished = true;
    state.textContent = "Ending the call";
    await Promise.race([saving, wait(3000)]);
    await agent?.stop().catch(() => {});
    const body = new URLSearchParams(dropped ? { dropped: "true" } : {});
    await fetch(address + "/end", { method: "POST", body }).catch(() => {});
    location.reload();
  }

  // Sarvam can end the call while its last words are still playing. Wait for them, but not for ever.
  async function letItFinish() {
    const latest = Date.now() + 15000;
    soundEnds = Math.max(soundEnds, Date.now());
    while (Date.now() < latest && Date.now() < soundEnds + 800) await wait(100);
  }

  function heard(message) {
    const text = (message.content || "").trim();
    if (!text) return;
    const body = new URLSearchParams({ speaker: message.role === "user" ? "user" : "bot", text });
    saving = saving.then(async () => {
      const answer = await fetch(address + "/heard", { method: "POST", body });
      if (!answer.ok) throw new Error();
      if ((await answer.json()).stop && !endedBySarvam) finish(false);
      await refresh();
    }).catch(() => { problem.textContent = "One line could not be saved. The call is still going."; });
  }

  talk.addEventListener("click", async () => {
    talk.disabled = true; problem.textContent = ""; state.textContent = "Allow the microphone to start";
    try {
      // Ask for the microphone first, so nobody is connected if the answer is no.
      const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
      microphone.getTracks().forEach(track => track.stop());
      const { ConversationAgent, BrowserAudioInterface } = await import("/static/sarvam-voice.js");
      agent = new ConversationAgent({
        apiKey: "",  // the desk adds the real key on the server
        baseUrl: address + "/voice/",
        config: {
          ...JSON.parse(page.dataset.voice),
          org_id: "desk", workspace_id: "desk", app_id: "desk",  // the desk puts in the real ones
          user_identifier: page.dataset.call, user_identifier_type: "custom",
          interaction_type: "call", input_sample_rate: 16000, output_sample_rate: 22050,
        },
        audioInterface: new BrowserAudioInterface(16000),
        transcriptCallback: heard,
        stateCallback: now => {
          if (finished) return;
          state.textContent = LABELS[now] || state.textContent;
          light.dataset.state = now;
        },
        audioLevelCallback: level => light.style.setProperty("--level", Math.min(level.rms * 6, 1)),
        // Each piece of speech, as it starts to play. Two bytes make one sample of sound.
        audioCallback: piece => {
          const samples = (piece.audio_base64 || "").length * 0.75 / 2;
          soundEnds = Math.max(soundEnds, Date.now()) + samples / 22050 * 1000;
        },
        endCallback: () => { endedBySarvam = true; },
      });
      await agent.start();
      if (!await agent.waitForConnect(12)) throw new Error("Sarvam did not connect.");
      talk.hidden = true;
    } catch (error) {
      await agent?.stop().catch(() => {});
      endedBySarvam = false;
      const refused = error.name === "NotAllowedError";
      problem.textContent = refused
        ? "The browser blocked the microphone. Allow it in the address bar, then try again."
        : "The voice call did not start. " + (error.message || "");
      state.textContent = "Not connected"; light.dataset.state = ""; talk.disabled = false;
      return;
    }
    // Watch for steps, for a call the desk has closed, and for a line that has dropped.
    while (!finished) {
      await refresh();
      if (endedBySarvam || status() !== "active") {
        await letItFinish();
        return finish(false);
      }
      if (!agent.isConnected()) return finish(true);
      await wait(700);
    }
  });

  document.getElementById("end").addEventListener("submit", event => {
    if (agent) { event.preventDefault(); finish(false); }
  });
}
