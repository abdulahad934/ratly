/* Google One Tap on Log In and Sign Up. The server decides when this file is on the page (a returning Google
   customer who did not just log out). Google's window needs a tap from the customer: nobody is signed in on their own.
   The ID token is posted to our server, which verifies it. If Google is blocked or unsupported, nothing shows and the
   Continue with Google button still works. */
(() => {
  const form = document.querySelector("[data-one-tap]");
  if (!form) return;
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client";
  script.async = true;
  script.addEventListener("load", () => {
    if (!window.google?.accounts?.id) return;
    google.accounts.id.initialize({
      client_id: form.dataset.client,
      nonce: form.dataset.nonce,
      auto_select: false,
      cancel_on_tap_outside: true,
      context: "signin",
      callback: ({ credential }) => {
        if (!credential || form.dataset.sent) return;
        form.dataset.sent = "1";
        form.elements.credential.value = credential;
        form.submit();
      },
    });
    google.accounts.id.prompt();
  });
  document.head.append(script);
})();
