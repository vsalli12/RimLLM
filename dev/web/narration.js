window.diaryNarration = (() => {
  const voice = document.getElementById('voice');
  const button = document.getElementById('narrate');
  const audio = document.getElementById('narration');
  const download = document.getElementById('download-narration');
  const status = document.getElementById('speech-status');
  let book, page, target, profiles = [], url, loading = false;

  function reset() {
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    if (url) URL.revokeObjectURL(url);
    url = null;
    audio.hidden = download.hidden = true;
    download.removeAttribute('href');
    status.textContent = '';
  }

  function chooseVoice() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(book)); } catch (_) {}
    const choices = [{id: 'default', name: 'VoiceStudio default'}, ...profiles];
    if (saved && !choices.some(item => item.id === saved.id)) choices.push(saved);
    voice.replaceChildren(...choices.map(item => new Option(item.name, item.id)));
    voice.value = saved?.id || 'default';
  }

  async function loadVoices() {
    try {
      const response = await fetch('/api/voices');
      if (!response.ok) throw new Error('VoiceStudio unavailable');
      profiles = (await response.json()).voices;
      chooseVoice();
    } catch (_) {
      if (!loading && page && !url) status.textContent = 'Open VoiceStudio and refresh to load voices. Saved audio can still play.';
    }
  }

  function show(diary, entry) {
    if (entry !== page) reset();
    page = entry;
    target = entry && {game: diary.game, timeline: diary.timeline, day: entry.day};
    const key = diary && `RimLLM.voice.${diary.game}.${diary.timeline}`;
    if (book !== key) {
      book = key;
      chooseVoice();
    }
    voice.disabled = button.disabled = !entry || loading;
    button.textContent = loading ? 'Narrating…' : url ? 'Replay' : 'Narrate';
  }

  voice.onchange = () => {
    reset();
    button.textContent = 'Narrate';
    const choice = {id: voice.value, name: voice.selectedOptions[0].text};
    try { localStorage.setItem(book, JSON.stringify(choice)); } catch (_) {}
  };

  button.onclick = async () => {
    const entry = page;
    if (!entry || loading) return;
    if (!url) {
      loading = true;
      voice.disabled = button.disabled = true;
      button.textContent = 'Narrating…';
      status.textContent = 'Preparing narration…';
      try {
        const response = await fetch('/api/narrate', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...target, voice: voice.value})
        });
        if (response.status === 404) throw new Error('Restart the RimLLM server to enable narration.');
        if (!response.ok) throw new Error((await response.json()).error || 'Narration failed.');
        const blob = await response.blob();
        if (page !== entry) return;
        url = URL.createObjectURL(blob);
        audio.src = download.href = url;
        download.download = entry.day ? `${entry.kind === 'battle' ? 'battle' : 'day'}${String(entry.day).padStart(3, '0')}.wav` : 'prologue.wav';
        audio.hidden = download.hidden = false;
        status.textContent = '';
      } catch (error) {
        if (page === entry) status.textContent = error.message;
        return;
      } finally {
        loading = false;
        voice.disabled = button.disabled = !page;
        button.textContent = url ? 'Replay' : 'Narrate';
      }
    }
    audio.currentTime = 0;
    try { await audio.play(); }
    catch (_) { if (entry === page) status.textContent = 'Press Play on the audio player to listen.'; }
  };
  audio.onplay = () => { status.textContent = ''; };
  return {show, loadVoices};
})();
