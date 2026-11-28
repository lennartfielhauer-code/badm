// Pings the Athenika server every 10 minutes, around the clock. Render's free plan puts it to sleep after 15 idle
// minutes, and a sleeping server needs up to a minute for the first answer (bad for a homeowner asking at 9 pm).
export default async () => {
  try {
    await fetch("https://site-chatbot-4d1l.onrender.com/health", { signal: AbortSignal.timeout(25000) });
  } catch {
    // The next run tries again; nothing to report.
  }
};

export const config = { schedule: "*/10 * * * *" };
