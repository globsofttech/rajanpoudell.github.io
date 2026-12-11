(function () {
    "use strict";

    /* ===== 1. MBBS Medical Preloader ===== */
    const preloader = document.getElementById("mbbs-preloader");
    if (preloader) {
        const hidePreloader = () => preloader.classList.add("is-done");
        window.addEventListener("load", () => setTimeout(hidePreloader, 450));
        setTimeout(hidePreloader, 1400);
    }

    /* ===== 2. Sticky Header & Mobile Nav ===== */
    const siteHeader = document.getElementById("siteHeader");
    const navBurger = document.getElementById("navBurger");
    const navMenu = document.getElementById("navMenu");

    if (siteHeader) {
        const onScroll = () => {
            siteHeader.classList.toggle("is-scrolled", window.scrollY > 24);
        };
        window.addEventListener("scroll", onScroll, { passive: true });
        onScroll();
    }

    if (navBurger && navMenu) {
        navBurger.addEventListener("click", () => {
            const open = navMenu.classList.toggle("is-open");
            navBurger.setAttribute("aria-expanded", String(open));
        });
        navMenu.querySelectorAll("a").forEach((link) => {
            link.addEventListener("click", () => {
                navMenu.classList.remove("is-open");
                navBurger.setAttribute("aria-expanded", "false");
            });
        });
    }

    /* ===== 3. Scroll Reveal ===== */
    const revealEls = document.querySelectorAll(".reveal");
    if (revealEls.length && "IntersectionObserver" in window) {
        const io = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("is-visible");
                        io.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.12, rootMargin: "0px 0px -30px 0px" }
        );
        revealEls.forEach((el) => io.observe(el));
    } else {
        revealEls.forEach((el) => el.classList.add("is-visible"));
    }

    /* ===== 4. 3D Pointer Tilt on Medical Cards & Portrait ===== */
    if (
        window.matchMedia("(pointer: fine)").matches &&
        !window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
        document.querySelectorAll(".tilt-3d").forEach((card) => {
            card.addEventListener("pointermove", (e) => {
                const rect = card.getBoundingClientRect();
                const x = (e.clientX - rect.left) / rect.width - 0.5;
                const y = (e.clientY - rect.top) / rect.height - 0.5;
                card.style.transform = `perspective(950px) rotateX(${(-y * 8).toFixed(2)}deg) rotateY(${(x * 8).toFixed(2)}deg) translateY(-4px)`;
            });
            card.addEventListener("pointerleave", () => {
                card.style.transform = "";
            });
        });
    }

    /* ===== 5. Interactive 3D DNA Double Helix & Cellular Canvas ===== */
    const dnaCanvas = document.getElementById("dna-3d-canvas");
    if (dnaCanvas) {
        const ctx = dnaCanvas.getContext("2d");
        let w = 0;
        let h = 0;
        let dpr = Math.min(window.devicePixelRatio || 1, 2);
        let mouseX = 0;
        let mouseY = 0;
        let targetTiltX = 0.22;
        let targetTiltY = 0;
        let angle = 0;

        const cells = Array.from({ length: 14 }, (_, i) => ({
            x: (Math.random() - 0.5) * 320,
            y: (Math.random() - 0.5) * 340,
            z: (Math.random() - 0.5) * 260,
            r: 5 + Math.random() * 10,
            speed: 0.004 + Math.random() * 0.006,
            phase: i * 0.9,
            isCrimson: i % 4 === 0,
        }));

        const resizeCanvas = () => {
            const rect = dnaCanvas.parentElement.getBoundingClientRect();
            w = rect.width;
            h = rect.height;
            dnaCanvas.width = w * dpr;
            dnaCanvas.height = h * dpr;
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        };

        resizeCanvas();
        window.addEventListener("resize", resizeCanvas);

        dnaCanvas.parentElement.addEventListener("pointermove", (e) => {
            const rect = dnaCanvas.parentElement.getBoundingClientRect();
            mouseX = (e.clientX - rect.left) / rect.width - 0.5;
            mouseY = (e.clientY - rect.top) / rect.height - 0.5;
            targetTiltY = mouseX * 0.65;
            targetTiltX = 0.22 - mouseY * 0.45;
        });

        function project3D(x, y, z) {
            // Rotate around X (tilt) and Z slightly
            const cosX = Math.cos(targetTiltX);
            const sinX = Math.sin(targetTiltX);
            const cosZ = Math.cos(0.32 + targetTiltY * 0.25);
            const sinZ = Math.sin(0.32 + targetTiltY * 0.25);

            // Tilt Z
            const x1 = x * cosZ - y * sinZ;
            const y1 = x * sinZ + y * cosZ;
            // Tilt X
            const y2 = y1 * cosX - z * sinX;
            const z2 = y1 * sinX + z * cosX;

            const fov = 520;
            const scale = fov / (fov + z2 + 120);
            return {
                sx: w / 2 + x1 * scale,
                sy: h / 2 - 12 + y2 * scale,
                scale,
                z: z2,
            };
        }

        function render3D() {
            ctx.clearRect(0, 0, w, h);
            angle += 0.018;

            const items = [];

            // Floating cellular spheres
            cells.forEach((c) => {
                c.phase += c.speed;
                const px = c.x + Math.sin(c.phase) * 14;
                const py = c.y + Math.cos(c.phase * 0.8) * 18;
                const p = project3D(px, py, c.z);
                items.push({
                    type: "cell",
                    z: p.z,
                    sx: p.sx,
                    sy: p.sy,
                    r: c.r * p.scale,
                    isCrimson: c.isCrimson,
                });
            });

            // DNA Double Helix rungs & nucleotides
            const pairs = 22;
            const radius = Math.min(w, h) * 0.19;
            const heightSpan = Math.min(h * 0.72, 340);

            for (let i = 0; i < pairs; i++) {
                const t = i / (pairs - 1);
                const y = (t - 0.5) * heightSpan;
                const theta = angle + t * Math.PI * 3.1;

                const xA = Math.cos(theta) * radius;
                const zA = Math.sin(theta) * radius;
                const xB = Math.cos(theta + Math.PI) * radius;
                const zB = Math.sin(theta + Math.PI) * radius;

                const pA = project3D(xA, y, zA);
                const pB = project3D(xB, y, zB);

                items.push({
                    type: "rung",
                    z: (pA.z + pB.z) / 2,
                    pA,
                    pB,
                });

                items.push({
                    type: "node",
                    z: pA.z,
                    sx: pA.sx,
                    sy: pA.sy,
                    r: 6.2 * pA.scale,
                    strand: "A",
                });

                items.push({
                    type: "node",
                    z: pB.z,
                    sx: pB.sx,
                    sy: pB.sy,
                    r: 6.2 * pB.scale,
                    strand: "B",
                });
            }

            // Painter's algorithm depth sort (back to front)
            items.sort((a, b) => b.z - a.z);

            items.forEach((item) => {
                if (item.type === "rung") {
                    ctx.beginPath();
                    ctx.moveTo(item.pA.sx, item.pA.sy);
                    ctx.lineTo(item.pB.sx, item.pB.sy);
                    ctx.strokeStyle = "rgba(13, 115, 119, 0.26)";
                    ctx.lineWidth = 1.6;
                    ctx.stroke();
                } else if (item.type === "node") {
                    const grad = ctx.createRadialGradient(
                        item.sx - item.r * 0.3,
                        item.sy - item.r * 0.3,
                        1,
                        item.sx,
                        item.sy,
                        item.r
                    );
                    if (item.strand === "A") {
                        grad.addColorStop(0, "#5EEAD4");
                        grad.addColorStop(1, "#0D7377");
                    } else {
                        grad.addColorStop(0, "#FDA4AF");
                        grad.addColorStop(1, "#C81E4B");
                    }
                    ctx.beginPath();
                    ctx.arc(item.sx, item.sy, Math.max(2, item.r), 0, Math.PI * 2);
                    ctx.fillStyle = grad;
                    ctx.fill();
                } else if (item.type === "cell") {
                    ctx.beginPath();
                    ctx.arc(item.sx, item.sy, Math.max(2, item.r), 0, Math.PI * 2);
                    ctx.fillStyle = item.isCrimson
                        ? "rgba(200, 30, 75, 0.14)"
                        : "rgba(20, 160, 152, 0.16)";
                    ctx.fill();
                    ctx.strokeStyle = item.isCrimson
                        ? "rgba(200, 30, 75, 0.28)"
                        : "rgba(13, 115, 119, 0.25)";
                    ctx.lineWidth = 1;
                    ctx.stroke();
                }
            });

            requestAnimationFrame(render3D);
        }

        render3D();
    }

    /* ===== 6. 4-Step Minimal Contact Wizard ===== */
    const wizard = document.getElementById("contactWizard");
    if (wizard) {
        const steps = wizard.querySelectorAll(".wizard-step");
        const dots = wizard.querySelectorAll(".wizard-dots span");
        const stepLabel = document.getElementById("wizardStepLabel");
        const errorBox = document.getElementById("wizardError");
        const noBox = document.getElementById("wizardNoBox");
        const successBox = document.getElementById("wizardSuccessBox");
        const formBody = document.getElementById("wizardStepsBody");
        const articleBanner = document.getElementById("articleRefBanner");
        const articleRefInput = document.getElementById("contactArticleRef");

        let currentStep = 1;
        let selectedTopic = "Medical / MBBS";

        function showStep(n) {
            currentStep = n;
            errorBox.textContent = "";
            steps.forEach((s) => {
                s.classList.toggle("is-active", Number(s.dataset.step) === n);
            });
            dots.forEach((d, idx) => {
                d.classList.toggle("is-active", idx + 1 === n);
                d.classList.toggle("is-done", idx + 1 < n);
            });
            if (stepLabel) {
                stepLabel.textContent = `STEP 0${n} / 04`;
            }
        }

        // Check if linked from OncoCare article ("Discuss this note")
        const params = new URLSearchParams(window.location.search);
        const qTopic = params.get("topic");
        const qArticle = params.get("article");
        if (qTopic || qArticle) {
            if (qTopic) selectedTopic = qTopic;
            if (qArticle && articleRefInput && articleBanner) {
                articleRefInput.value = qArticle;
                articleBanner.style.display = "flex";
                articleBanner.querySelector("span").textContent = `Referencing: ${qArticle}`;
            }
            wizard.querySelectorAll(".topic-choice").forEach((btn) => {
                btn.classList.toggle("is-selected", btn.dataset.topic === selectedTopic);
            });
            showStep(3);
        }

        // Step 1: Yes / No
        const yesBtn = document.getElementById("wizardYesBtn");
        const noBtn = document.getElementById("wizardNoBtn");
        const reopenBtn = document.getElementById("wizardReopenBtn");
        const resetBtn = document.getElementById("wizardResetBtn");

        if (yesBtn) {
            yesBtn.addEventListener("click", () => {
                noBox.style.display = "none";
                formBody.style.display = "block";
                showStep(2);
            });
        }

        if (noBtn) {
            noBtn.addEventListener("click", () => {
                formBody.style.display = "none";
                noBox.style.display = "block";
            });
        }

        if (reopenBtn) {
            reopenBtn.addEventListener("click", () => {
                noBox.style.display = "none";
                formBody.style.display = "block";
                showStep(1);
            });
        }

        if (resetBtn) {
            resetBtn.addEventListener("click", () => {
                successBox.style.display = "none";
                formBody.style.display = "block";
                document.getElementById("contactName").value = "";
                document.getElementById("contactEmail").value = "";
                document.getElementById("contactMessage").value = "";
                showStep(1);
            });
        }

        // Step 2: Topic selection auto-advances
        wizard.querySelectorAll(".topic-choice").forEach((btn) => {
            btn.addEventListener("click", () => {
                wizard.querySelectorAll(".topic-choice").forEach((b) => b.classList.remove("is-selected"));
                btn.classList.add("is-selected");
                selectedTopic = btn.dataset.topic;
                showStep(3);
                const nameEl = document.getElementById("contactName");
                if (nameEl) setTimeout(() => nameEl.focus(), 180);
            });
        });

        // Back buttons
        wizard.querySelectorAll("[data-go-step]").forEach((btn) => {
            btn.addEventListener("click", () => {
                showStep(Number(btn.dataset.goStep));
            });
        });

        // Step 3 -> Step 4
        const step3Next = document.getElementById("step3NextBtn");
        if (step3Next) {
            step3Next.addEventListener("click", () => {
                const name = document.getElementById("contactName").value.trim();
                const email = document.getElementById("contactEmail").value.trim();
                if (name.length < 2) {
                    errorBox.textContent = "Please enter your name.";
                    return;
                }
                if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
                    errorBox.textContent = "Please enter a valid email address.";
                    return;
                }
                showStep(4);
                const msgEl = document.getElementById("contactMessage");
                if (msgEl) setTimeout(() => msgEl.focus(), 180);
            });
        }

        // Step 4 Submit
        const submitBtn = document.getElementById("wizardSubmitBtn");
        if (submitBtn) {
            submitBtn.addEventListener("click", async () => {
                const name = document.getElementById("contactName").value.trim();
                const email = document.getElementById("contactEmail").value.trim();
                const message = document.getElementById("contactMessage").value.trim();
                const article_ref = articleRefInput ? articleRefInput.value.trim() : "";

                if (message.length < 3) {
                    errorBox.textContent = "Please type a short note before sending.";
                    return;
                }

                errorBox.textContent = "";
                const origHtml = submitBtn.innerHTML;
                submitBtn.disabled = true;
                submitBtn.innerHTML = '<i class="ri-loader-4-line"></i> Sending...';

                try {
                    const res = await fetch("/api/contact", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            name,
                            email,
                            topic: selectedTopic,
                            article_ref,
                            message,
                        }),
                    });
                    const data = await res.json();
                    if (!res.ok || !data.ok) {
                        throw new Error(data.error || "Could not send message.");
                    }
                    formBody.style.display = "none";
                    successBox.style.display = "block";
                    document.getElementById("successRefText").textContent =
                        `Topic: ${selectedTopic} • Received by Dr. Rajan Poudel.`;
                } catch (err) {
                    errorBox.textContent = err.message;
                } finally {
                    submitBtn.disabled = false;
                    submitBtn.innerHTML = origHtml;
                }
            });
        }
    }
})();
