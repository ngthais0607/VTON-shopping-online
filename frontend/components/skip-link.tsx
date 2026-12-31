const TARGET = "content";

/** The first stop for a keyboard: jumps over the menu to the <SkipTarget /> placed after it. */
export function SkipLink() {
  return <a href={`#${TARGET}`} className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:bg-foreground focus:px-4 focus:py-3 focus:text-sm focus:text-background">Skip to content</a>;
}

/** The margin is the height of the fixed header, which would otherwise cover the first control after the jump. */
export function SkipTarget() {
  return <div id={TARGET} tabIndex={-1} className="scroll-mt-16 outline-none lg:scroll-mt-[106px]" />;
}
