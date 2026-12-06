"""The masthead shared by the standalone HTML reports, embedded at render time."""

MASTHEAD = """
@media screen{
  .masthead,.doc-shelf a{
    --cover-ink:#25214d;--cover-lines:#bbb4ff;--cover-disc:#ffb294;
  }
  .masthead.test-procedure,.doc-shelf .test-procedure{--cover-ink:#193b46;--cover-lines:#9bdbd5;--cover-disc:#ffcf87}
  .masthead.test-report,.doc-shelf .test-report{--cover-ink:#3b2851;--cover-lines:#dfaeeb;--cover-disc:#ffc49c}
  .masthead{
    position:relative;isolation:isolate;overflow:hidden;
    padding:clamp(24px,4vw,48px);padding-inline-end:28%;border-radius:18px;
    background:var(--cover-ink);color:#fff;
  }
  .masthead::before,.masthead::after{
    content:"";position:absolute;z-index:-1;pointer-events:none;
  }
  .masthead::before{
    inset:0 0 0 73%;border-top-left-radius:100% 130%;
    background:repeating-radial-gradient(ellipse 65% 145% at 74% 110%,
      transparent 0 8px,var(--cover-lines) 9px 11px,transparent 12px 17px);
  }
  .masthead::after{
    width:clamp(20px,3vw,42px);aspect-ratio:1;border-radius:50%;
    inset:14% 6% auto auto;background:var(--cover-disc);
  }
  .masthead h1{margin:0;font-size:clamp(1.8rem,3.6vw,3.2rem);
    line-height:1.15;letter-spacing:-.04em;text-wrap:balance}
}
@media screen and (max-width:720px){
  .masthead{padding:24px 20px;padding-inline-end:20%;border-radius:12px}
  .masthead::before{inset-inline-start:86%}.masthead::after{width:16px;right:4%}
}
"""
