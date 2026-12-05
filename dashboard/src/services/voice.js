// Spoken prompts and short sounds for face enrollment. The person being enrolled looks at the camera, not
// at the screen, so every step is also said out loud (Web Speech API, built into Chrome, Edge, Safari and
// Firefox) and every captured photo makes a short beep. Thai voice if the device has one, else English.
//
// Only fixed phrases from the tables below are ever spoken (keyed by the step / hint codes the gateway
// sends), never text from the network.

const PHRASES = {
  th: {
    ready: 'ไปยืนหน้ากล้อง ห่างประมาณครึ่งเมตร',
    straight: 'มองตรงที่กล้อง',
    left: 'ค่อย ๆ หันหน้าไปทางซ้าย',
    right: 'ค่อย ๆ หันหน้าไปทางขวา',
    done: 'ลงทะเบียนเสร็จแล้ว ขอบคุณ',
    failed: 'ลงทะเบียนไม่สำเร็จ ลองใหม่อีกครั้ง',
    no_face: 'ไม่เห็นใบหน้า',
    many_faces: 'ขอคนเดียวในภาพ',
    too_far: 'เข้ามาใกล้อีกนิด',
    low_light: 'แสงน้อย หันหน้าเข้าหาแสง',
    unclear: 'ใบหน้าไม่ชัด',
    blurry: 'อยู่นิ่ง ๆ',
    look_straight: 'มองตรงที่กล้อง',
    turn_more: 'หันอีกนิด',
    other_side: 'หันไปอีกด้าน',
  },
  en: {
    ready: 'Stand in front of the camera, about half a metre away',
    straight: 'Look straight at the camera',
    left: 'Slowly turn your head to the left',
    right: 'Now slowly turn your head to the right',
    done: 'All done. Thank you',
    failed: 'Enrollment failed. Please try again',
    no_face: 'I cannot see your face',
    many_faces: 'Only one person, please',
    too_far: 'Come a little closer',
    low_light: 'Too dark. Face the light',
    unclear: 'Face not clear',
    blurry: 'Hold still',
    look_straight: 'Look straight at the camera',
    turn_more: 'Turn a little more',
    other_side: 'Turn to the other side',
  },
};

// Thai text for the on-screen guide (always Thai, whatever voice is available).
export const thaiText = (key) => PHRASES.th[key] || '';

const synth = () => (typeof window !== 'undefined' ? window.speechSynthesis : undefined);

function pickVoice() {
  const voices = synth()?.getVoices?.() || [];
  return voices.find((v) => v.lang?.toLowerCase().startsWith('th')) || null;
}

export function createVoice() {
  let enabled = true;
  let audio = null;
  let thai = pickVoice();
  synth()?.addEventListener?.('voiceschanged', () => { thai = pickVoice(); });

  const lang = () => (thai ? 'th' : 'en');

  return {
    get enabled() { return enabled; },
    get language() { return lang(); },
    setEnabled(on) {
      enabled = on;
      if (!on) synth()?.cancel();
    },
    // Must run inside a click: browsers (iOS Safari especially) only allow sound after a user gesture.
    unlock() {
      try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        audio.resume?.();
      } catch { audio = null; }
      const s = synth();
      if (s) {
        const u = new SpeechSynthesisUtterance(' ');
        u.volume = 0;
        s.speak(u);
      }
    },
    phrase(key) {
      return PHRASES[lang()][key] || PHRASES.en[key] || '';
    },
    speaking() {
      return !!synth()?.speaking;
    },
    // interrupt: cut off what is being said (a new step matters more than an old hint).
    say(key, { interrupt = false } = {}) {
      const s = synth();
      const text = PHRASES[lang()][key];
      if (!enabled || !s || !text) return;
      if (interrupt) s.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = thai ? 'th-TH' : 'en-US';
      if (thai) u.voice = thai;
      u.rate = 0.95;
      s.speak(u);
    },
    // Short tone: tick = countdown second, go = start of a step, snap = photo taken, done = finished.
    beep(kind = 'snap') {
      if (!enabled || !audio) return;
      const tones = { tick: [660, 0.08], go: [990, 0.18], snap: [1320, 0.05], done: [880, 0.35] };
      const [freq, len] = tones[kind] || tones.snap;
      try {
        const osc = audio.createOscillator();
        const gain = audio.createGain();
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.18, audio.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + len);
        osc.connect(gain).connect(audio.destination);
        osc.start();
        osc.stop(audio.currentTime + len);
      } catch { /* no sound is fine: the screen still shows everything */ }
    },
    vibrate(ms = 40) {
      if (enabled) navigator.vibrate?.(ms);
    },
    stop() {
      synth()?.cancel();
    },
  };
}
