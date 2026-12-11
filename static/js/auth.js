// Sign-in pages: a Show/Hide button for each password field. Without JavaScript the fields simply work as usual.
(function () {
  document.querySelectorAll(".auth-card input[type=password]").forEach(function (input) {
    var wrap = document.createElement("span");
    wrap.className = "pw";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var button = document.createElement("button");
    button.type = "button";
    button.className = "pw__toggle";
    var word = document.createElement("span"), hint = document.createElement("span");
    word.textContent = "Show";
    hint.className = "sr-only";
    hint.textContent = " password";
    button.append(word, hint);
    button.setAttribute("aria-controls", input.id);
    button.addEventListener("click", function () {
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      word.textContent = show ? "Hide" : "Show";
    });
    wrap.appendChild(button);
  });
  // Sending the form always sends the password field as a password (never left visible on the next page).
  document.addEventListener("submit", function (e) {
    e.target.querySelectorAll && e.target.querySelectorAll(".pw input").forEach(function (i) { i.type = "password"; });
  });
})();
