import gsap from "gsap";

export function shouldSkipMotion(): boolean {
  if (typeof window === "undefined") {
    return true;
  }
  if (
    typeof navigator !== "undefined" &&
    navigator.userAgent.toLowerCase().includes("jsdom")
  ) {
    return true;
  }
  if (typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  return false;
}

export function animateMaskedReveal(
  scope: HTMLElement | null,
  selector = ".reveal-line",
): () => void {
  if (!scope || shouldSkipMotion()) {
    return () => {};
  }
  const targets = scope.querySelectorAll(selector);
  if (targets.length === 0) {
    return () => {};
  }
  const ctx = gsap.context(() => {
    gsap.from(targets, {
      yPercent: 105,
      duration: 0.85,
      ease: "power4.out",
      stagger: 0.08,
      clearProps: "transform",
    });
  }, scope);
  return () => ctx.revert();
}

export function animateHairlineDraw(
  scope: HTMLElement | null,
  selector = ".hairline-draw",
): () => void {
  if (!scope || shouldSkipMotion()) {
    return () => {};
  }
  const targets = scope.querySelectorAll(selector);
  if (targets.length === 0) {
    return () => {};
  }
  const ctx = gsap.context(() => {
    gsap.from(targets, {
      scaleX: 0,
      transformOrigin: "left center",
      duration: 0.7,
      ease: "power3.inOut",
      stagger: 0.05,
      clearProps: "transform",
    });
  }, scope);
  return () => ctx.revert();
}

export function animateStaggerDossier(
  scope: HTMLElement | null,
  selector = ".dossier-stagger",
): () => void {
  if (!scope || shouldSkipMotion()) {
    return () => {};
  }
  const targets = scope.querySelectorAll(selector);
  if (targets.length === 0) {
    return () => {};
  }
  const ctx = gsap.context(() => {
    gsap.from(targets, {
      y: 16,
      opacity: 0,
      duration: 0.65,
      ease: "power3.out",
      stagger: 0.06,
      clearProps: "transform,opacity",
    });
  }, scope);
  return () => ctx.revert();
}

export function animateDrawerIn(drawerEl: HTMLElement | null): () => void {
  if (!drawerEl || shouldSkipMotion()) {
    return () => {};
  }
  const ctx = gsap.context(() => {
    gsap.from(drawerEl, {
      x: 48,
      opacity: 0,
      duration: 0.4,
      ease: "power3.out",
      clearProps: "transform,opacity",
    });
  }, drawerEl);
  return () => ctx.revert();
}

export function animateModalIn(
  backdropEl: HTMLElement | null,
  cardEl: HTMLElement | null,
): () => void {
  if (!backdropEl || !cardEl || shouldSkipMotion()) {
    return () => {};
  }
  const ctx = gsap.context(() => {
    gsap.from(backdropEl, {
      opacity: 0,
      duration: 0.25,
      ease: "power2.out",
      clearProps: "opacity",
    });
    gsap.from(cardEl, {
      y: 20,
      opacity: 0,
      duration: 0.35,
      ease: "power3.out",
      clearProps: "transform,opacity",
    });
  }, backdropEl);
  return () => ctx.revert();
}
