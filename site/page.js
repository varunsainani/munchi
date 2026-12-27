// Which half of Munchi belongs on this device?
const android = /Android/i.test(navigator.userAgent), small = matchMedia("(pointer: coarse)").matches && innerWidth < 900;
document.documentElement.dataset.on = android || small ? "phone" : "computer";

// The band, woven the same way as on the phone: five threads around one circle. A voice loosens the weave.
const cloth = document.querySelector("header.cloth"), band = document.querySelector(".band"), dye = document.querySelector(".dye");
if (band) {
  const canvas = band.querySelector("canvas"), pen = canvas.getContext("2d"), TAU = Math.PI * 2;
  const words = document.querySelector(".words"), note = document.querySelector(".note"), still = matchMedia("(prefers-reduced-motion: reduce)");
  let mood = "idle", energy = 0.1, wanted = 0.1, closed = 0, seen = true, colours;

  const read = () => {
    const style = getComputedStyle(cloth);
    colours = Object.fromEntries(["thread", "button", "mark"].map((name) => [name, style.getPropertyValue(`--${name}`).trim()]));
  };

  function draw(t) {
    const side = canvas.width, middle = side / 2, radius = side * 0.385, mark = side * 0.6 * 0.42;
    pen.clearRect(0, 0, side, side);
    pen.lineJoin = pen.lineCap = "round";
    pen.strokeStyle = colours.thread;
    for (let thread = 0; thread < 5; thread++) {
      const swing = (0.04 + energy * 0.16) * radius * (1 - closed), phase = (thread * TAU) / 5 + t * (0.9 + energy * 1.4) * (thread % 2 ? -1 : 1);
      pen.beginPath();
      for (let i = 0; i <= 180; i++) {
        const angle = (i / 180) * TAU + (mood === "working" ? t * 1.4 : 0), r = radius + swing * Math.sin(8 * angle + phase) + swing * 0.45 * Math.sin(3 * angle - phase * 0.7);
        pen.lineTo(middle + r * Math.cos(angle), middle + r * Math.sin(angle));
      }
      pen.closePath();
      pen.globalAlpha = thread ? 0.6 : 0.95;
      pen.lineWidth = side * (thread ? 0.0052 : 0.0074);
      pen.stroke();
    }
    pen.globalAlpha = 1;
    pen.fillStyle = colours.button;
    pen.beginPath();
    pen.arc(middle, middle, side * 0.3, 0, TAU);
    pen.fill();
    pen.fillStyle = pen.strokeStyle = colours.mark;
    if (mood === "done") {
      pen.lineWidth = mark * 0.17;
      pen.beginPath();
      pen.moveTo(middle - mark * 0.5, middle + mark * 0.02);
      pen.lineTo(middle - mark * 0.14, middle + mark * 0.36);
      pen.lineTo(middle + mark * 0.52, middle - mark * 0.36);
      pen.stroke();
    } else if (mood === "listening") {
      const box = mark * 0.72;
      pen.beginPath();
      pen.roundRect(middle - box / 2, middle - box / 2, box, box, box * 0.2);
      pen.fill();
    } else {
      const wide = mark * 0.44, top = middle - mark * 0.62, head = mark * 0.78, cup = mark * 0.42, level = top + head * 0.72;
      pen.beginPath();
      pen.roundRect(middle - wide / 2, top, wide, head, wide / 2);
      pen.fill();
      pen.lineWidth = mark * 0.085;
      pen.beginPath();
      pen.arc(middle, level, cup, 0, Math.PI);
      pen.moveTo(middle, level + cup);
      pen.lineTo(middle, level + cup + mark * 0.2);
      pen.moveTo(middle - mark * 0.24, level + cup + mark * 0.2);
      pen.lineTo(middle + mark * 0.24, level + cup + mark * 0.2);
      pen.stroke();
    }
  }

  let last = 0, running = 0;
  function frame(now) {
    const passed = Math.min((now - last) / 1000, 0.1);
    last = now;
    if (!paused) {
      energy += (wanted * (mood === "listening" ? 0.55 + 0.45 * Math.sin(now / 130) * Math.sin(now / 71) : 1) - energy) * Math.min(1, passed * 9);
      closed += ((mood === "done" ? 0.85 : 0) - closed) * Math.min(1, passed * 7);
      running += passed;
    }
    if (seen) draw(running);
    if (!still.matches) requestAnimationFrame(frame);
  }

  // The new colour spreads through the cloth from the band.
  const DYES = { idle: "#8c1c3b", listening: "#f6a82b", working: "#163161", asking: "#fff4e3", done: "#cce3a7" };
  let drying;
  function become(next) {
    if (next === mood) return;
    const box = band.getBoundingClientRect(), all = cloth.getBoundingClientRect();
    clearTimeout(drying);
    const finish = () => {
      cloth.style.removeProperty("--cloth");
      dye.classList.remove("spreads");
      dye.style.removeProperty("--new");
    };
    finish();
    const before = DYES[mood];
    mood = next;
    cloth.dataset.mood = next;
    wanted = { listening: 1, working: 0.5, asking: 0.25 }[next] ?? 0.1;
    read();
    if (still.matches) {
      closed = next === "done" ? 0.85 : 0;
      draw(0);
      return;
    }
    cloth.style.setProperty("--cloth", before);
    dye.style.setProperty("--x", `${box.left + box.width / 2 - all.left}px`);
    dye.style.setProperty("--y", `${box.top + box.height / 2 - all.top}px`);
    dye.style.setProperty("--new", DYES[next]);
    dye.getBoundingClientRect();
    dye.classList.add("spreads");
    drying = setTimeout(finish, 900);
  }

  // What the band shows, one after the other and without end: things Munchi really does, in the words it really uses.
  const SCENES = [
    [["listening", "Open Wikipedia and look for Lahore"], ["working", "Open Wikipedia and look for Lahore", "Find Lahore on Wikipedia"], ["done", "Here is Lahore on Wikipedia", "I'm still listening"]],
    [["listening", "What is 18 percent of 4,500?"], ["done", "18% of 4500 = 810", "I'm still listening"]],
    [["listening", "Tell Nadia on Slack that I'm ten minutes late"], ["asking", "To Nadia Khan, by Slack: “I'm ten minutes late.” Shall I send this?", "Now you say yes, no, or something else"], ["listening", "Yes, send it"], ["done", "Sent to Nadia Khan", "I'm still listening"]],
    [["listening", "Write a note that the report is due on Monday"], ["working", "Write a note that the report is due on Monday", "On it"], ["done", "Noted: the report is due on Monday", "I'm still listening"]],
  ];
  const hold = document.querySelector(".hold");
  let turn = 0, playing = 0, paused = false;
  // Time only passes while somebody can see it.
  const wait = async (ms) => {
    for (let left = ms; left > 0; ) {
      await new Promise((done) => setTimeout(done, Math.min(left, 100)));
      if (seen && !document.hidden && !paused) left -= 100;
    }
  };
  async function play() {
    const mine = ++playing;
    do {
      await show(SCENES[turn++ % SCENES.length], mine);
      if (mine !== playing) return;
      become("idle");
      words.textContent = "Tap the band for the next one";
      note.textContent = "";
      await wait(1800);
    } while (mine === playing && !still.matches);
  }
  async function show(scene, mine) {
    for (const [next, text, more = ""] of scene) {
      become(next);
      note.textContent = more;
      if (next === "listening" && !still.matches) {
        const parts = text.split(" ");
        for (let i = 1; i <= parts.length; i++) {
          words.textContent = parts.slice(0, i).join(" ");
          await wait(190);
          if (mine !== playing) return;
        }
        await wait(700);
      } else {
        words.textContent = text;
        await wait(next === "working" ? 1500 : next === "asking" ? 3400 : 3200);
      }
      if (mine !== playing) return;
    }
  }

  const pause = (on) => {
    paused = on;
    hold.textContent = on ? "Go on" : "Pause";
  };
  hold.hidden = still.matches;
  hold.addEventListener("click", () => pause(!paused));
  band.addEventListener("click", () => { pause(false); play(); });
  new IntersectionObserver(([entry]) => (seen = entry.isIntersecting)).observe(band);
  read();
  if (still.matches) draw(0);
  else {
    requestAnimationFrame(frame);
    setTimeout(() => { if (!playing) play(); }, 1200);
  }
}

// Asking for a code without leaving the page. Without this script the form still works by itself.
const form = document.querySelector(".ask");
if (form) {
  const answer = form.querySelector(".answer"), send = form.querySelector("button");
  for (const link of document.querySelectorAll("[data-plan]")) link.addEventListener("click", () => { form.elements.plan.value = link.dataset.plan; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    send.disabled = true;
    answer.dataset.good = "";
    answer.textContent = "Sending";
    let good = false, words = "We couldn't be reached. Check your internet and try again.";
    try {
      const reply = await fetch(form.action, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Object.fromEntries(new FormData(form))) });
      const said = await reply.json();
      good = reply.ok;
      words = good ? (form.elements.plan.value === "Band" ? "Thank you. We'll write to you when the band is ready." : "Thank you. We'll send your code there.") : said.error;
    } catch {}
    answer.dataset.good = good;
    answer.textContent = words;
    send.disabled = false;
    if (good) for (const field of ["name", "contact"]) form.elements[field].value = "";
  });
}
