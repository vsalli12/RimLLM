const refreshGeneration = (() => {
  const popup = document.querySelector('#generation-progress');
  let timer;
  let request = 0;
  let running = false;

  async function refresh() {
    const current = ++request;
    clearTimeout(timer);
    try {
      const response = await fetch('/api/generation');
      if (!response.ok) return;
      const job = await response.json();
      if (current !== request) return;

      running = job.running;
      let text = '';
      if (running) {
        const progress = job.progress;
        text = job.regeneration ? `Regenerating day ${job.regeneration.day}…` : progress
          ? `Generating: Day ${progress.day} of ${progress.last_day}`
          : 'Preparing diary…';
      }
      if (popup.textContent !== text) popup.textContent = text;
      document.dispatchEvent(new CustomEvent('generationstatus', {detail: job}));
    } catch (error) {
      // Keep the last known progress until the next successful poll.
    } finally {
      if (current === request) timer = setTimeout(refresh, running ? 2000 : 5000);
    }
  }

  addEventListener('pageshow', event => {
    if (event.persisted && request) refresh();
  });
  return refresh;
})();
