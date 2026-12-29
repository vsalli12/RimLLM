const refreshGeneration = (() => {
  const popup = document.querySelector('#generation-progress');
  let timer;
  let request = 0;
  let running = false;
  let clearResult;

  function metrics(output) {
    return `${output.tokens.toLocaleString()} tokens · ${output.tokens_per_second.toFixed(1)} tok/s`;
  }

  async function refresh() {
    const current = ++request;
    clearTimeout(timer);
    try {
      const response = await fetch('/api/generation');
      if (!response.ok) return;
      const job = await response.json();
      if (current !== request) return;

      const wasRunning = running;
      running = job.running;
      if (running) {
        clearTimeout(clearResult);
        clearResult = null;
        popup.classList.remove('finished');
        const progress = job.progress;
        const unit = job.regeneration?.timeline?.startsWith('combat-') ? 'battle' : 'day';
        const title = job.regeneration ? `Regenerating ${unit} ${job.regeneration.day}` : progress?.day
          ? `${progress.mode === 'combat' ? 'Generating battle' : 'Generating: Day'} ${progress.day} of ${progress.last_day}`
          : 'Preparing diary';
        const lines = [title];
        if (progress?.stage) lines.push(progress.stage + '…');
        const last = progress?.last_output;
        if (last && last.stage !== progress.stage) {
          lines.push(`Last · ${last.stage} · ${metrics(last)}`);
        }
        const text = lines.join('\n');
        if (popup.textContent !== text) popup.textContent = text;
      } else if (wasRunning && job.writing) {
        popup.classList.add('finished');
        popup.textContent = `Last entry written\n${metrics(job.writing)}`;
        clearResult = setTimeout(() => {
          popup.textContent = '';
          clearResult = null;
        }, 5000);
      } else if (!clearResult) {
        popup.classList.remove('finished');
        const text = job.events_per_second
          ? `Receiving events: ${job.events_per_second.toLocaleString()}/s` : '';
        if (popup.textContent !== text) popup.textContent = text;
      }
      document.dispatchEvent(new CustomEvent('generationstatus', {detail: job}));
    } catch (error) {
      // Keep the last known progress until the next successful poll.
    } finally {
      if (current === request) timer = setTimeout(refresh, running ? 1000 : 750);
    }
  }

  addEventListener('pageshow', event => {
    if (event.persisted && request) refresh();
  });
  return refresh;
})();
