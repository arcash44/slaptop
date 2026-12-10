// Building page elements, the same way in every script: slaptop.el(tag, className, text).
// Text goes in with textContent only: data comes from outside APIs, never as HTML.
(function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  window.slaptop = Object.assign(window.slaptop || {}, { el });
})();
