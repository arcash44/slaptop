// The home page's greeting (templates/home.html): good morning, afternoon or evening by the
// visitor's own clock, and today's date in their time zone. Words and hours: data-greetings
// (core/config.py GREETINGS, [[start hour, text], ...]); date: data-date-format (DATE_FORMAT).
(function () {
  const root = document.querySelector("[data-greetings]");
  if (!root) return;
  const now = new Date();
  const greetings = JSON.parse(root.dataset.greetings);
  const [, greeting] = greetings.filter(([hour]) => hour <= now.getHours()).pop() || greetings.at(-1);
  root.querySelector("[data-greeting]").textContent = greeting;
  root.querySelector("[data-date]").textContent = new Intl.DateTimeFormat(
    document.documentElement.lang, JSON.parse(root.dataset.dateFormat)).format(now);
})();
