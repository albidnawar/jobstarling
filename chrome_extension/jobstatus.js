// Job Finder: notices when a job page you open says the job has closed, and tells your Job Finder portal
// so the job drops out of your lists. It only reads the page you are on and only talks to the portal on this PC.
(() => {
  if (window.top !== window || window.__jfStatus) return;
  window.__jfStatus = true;
  const CLOSED = /no longer accepting applications|not accepting applications|applications (?:are|is) (?:now )?closed|this job (?:is no longer available|has expired|has been closed|is closed|posting (?:has )?expired|is no longer (?:open|active))|this (?:position|vacancy|role|opening|job posting) (?:is no longer available|has been filled|has been closed|is closed|has expired)|(?:job|position|posting) (?:is )?no longer available|job (?:posting )?has expired|position has been filled/i;
  const DEADLINE = /(?:application\s+)?deadline\s*:?\s*(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3})[a-z]*,?\s+(\d{4})/i;
  const MON = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
  let sent = false;

  function verdict() {
    const main = document.querySelector("main, [role='main'], #content, .job-details, article") || document.body;
    const text = (main.innerText || "").slice(0, 60000);
    const m = text.match(CLOSED);
    if (m) return m[0];
    const d = text.match(DEADLINE);
    if (d) {
      const mi = MON.indexOf(d[2].toLowerCase()), when = new Date(+d[3], mi, +d[1]), today = new Date(); today.setHours(0, 0, 0, 0);
      if (mi >= 0 && when < today) return `the application deadline passed on ${d[1]} ${d[2]} ${d[3]}`;
    }
    return null;
  }
  function look() {
    if (sent) return;
    const why = verdict();
    if (!why) return;
    sent = true;
    try { chrome.runtime.sendMessage({type: "hiring", url: location.href, state: "closed", note: why}).catch(() => {}); } catch {}
  }
  // job pages often render after load: look a few times, then stop
  [1500, 4000, 9000].forEach(t => setTimeout(look, t));
})();
