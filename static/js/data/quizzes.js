// Quiz questions and scoring
export const QUIZ_QUESTIONS = [
  {
    q: 'How often do you want to trade?',
    hint: 'Think about how many buy or sell decisions you want to make per month.',
    options: [
      { id: 'a', text: 'Daily or several times per week' },
      { id: 'b', text: 'Every 1–2 weeks' },
      { id: 'c', text: 'Once a month or less' },
      { id: 'd', text: 'Set it and forget it (quarterly rebalance)' },
    ],
  },
  {
    q: "What's your comfort level with losses?",
    hint: 'A "drawdown" is a temporary drop from a portfolio\'s peak — it always happens in investing.',
    options: [
      { id: 'a', text: 'I can handle 30%+ drops — bigger risk, bigger reward' },
      { id: 'b', text: "I'm OK with 15–25% dips" },
      { id: 'c', text: 'I prefer small, steady gains with less than 15% max loss' },
      { id: 'd', text: 'I want near-bond-like stability, minimal volatility' },
    ],
  },
  {
    q: 'What trading style appeals to you most?',
    hint: "There's no right answer — just pick what excites you.",
    options: [
      { id: 'a', text: 'Riding big, multi-month uptrends' },
      { id: 'b', text: 'Buying dips and selling bounces (mean reversion)' },
      { id: 'c', text: 'Exploiting predictable patterns like earnings or month-end effects' },
      { id: 'd', text: 'Diversifying across assets and letting math manage risk' },
    ],
  },
  {
    q: 'How much time can you dedicate to monitoring your trades?',
    hint: "Be honest — many strategies fail because traders can't follow their own rules.",
    options: [
      { id: 'a', text: 'I check the market every day' },
      { id: 'b', text: 'A few times per week' },
      { id: 'c', text: 'About once a week' },
      { id: 'd', text: 'Monthly or less' },
    ],
  },
  {
    q: 'How familiar are you with technical indicators?',
    hint: 'Examples include RSI, moving averages, ATR, and Bollinger Bands.',
    options: [
      { id: 'a', text: "Expert — I'm comfortable reading charts and indicators" },
      { id: 'b', text: 'Intermediate — I understand the basics' },
      { id: 'c', text: 'Beginner — not much, keep it simple' },
      { id: 'd', text: "None — I just want clear buy/sell signals" },
    ],
  },
];

// points[question][answer] = { strategy: points }
export const QUIZ_SCORING = [
  // Q1: how often
  {
    a: { 'RSI Mean Reversion': 3, 'High Frequency Scalp': 3, 'Oversold Bounce': 2, 'Volatility Filter': 2, 'Earnings Season': 1 },
    b: { 'Momentum Surfer': 3, 'Swing Trader': 3, 'Volume Breakout': 2, 'Golden Cross Hunter': 2, 'Trend Following': 1 },
    c: { 'Sector Rotation': 3, 'Conservative Long-Term': 3, 'Tactical Asset Allocation': 2, 'Golden Cross Hunter': 1 },
    d: { 'Tactical Asset Allocation': 3, 'Conservative Long-Term': 3, 'Classic Balanced': 2, 'Sector Rotation': 1 },
  },
  // Q2: losses
  {
    a: { 'High Frequency Scalp': 3, 'Volume Breakout': 2, 'Volatility Filter': 2, 'Momentum Surfer': 2, 'Earnings Season': 1 },
    b: { 'Momentum Surfer': 3, 'Swing Trader': 3, 'Trend Following': 2, 'Golden Cross Hunter': 2, 'Volume Breakout': 1 },
    c: { 'Oversold Bounce': 3, 'RSI Mean Reversion': 3, 'Earnings Season': 2, 'Classic Balanced': 1, 'Tactical Asset Allocation': 1 },
    d: { 'Conservative Long-Term': 3, 'Tactical Asset Allocation': 3, 'Sector Rotation': 1, 'Classic Balanced': 1 },
  },
  // Q3: style
  {
    a: { 'Volume Breakout': 3, 'Momentum Surfer': 3, 'Trend Following': 3, 'Golden Cross Hunter': 2, 'Swing Trader': 1 },
    b: { 'RSI Mean Reversion': 3, 'Oversold Bounce': 3, 'High Frequency Scalp': 2, 'Volatility Filter': 1 },
    c: { 'Earnings Season': 3, 'Sector Rotation': 3, 'Classic Balanced': 1 },
    d: { 'Conservative Long-Term': 3, 'Tactical Asset Allocation': 3, 'Sector Rotation': 2 },
  },
  // Q4: time
  {
    a: { 'RSI Mean Reversion': 3, 'High Frequency Scalp': 3, 'Volatility Filter': 2, 'Oversold Bounce': 2, 'Earnings Season': 1 },
    b: { 'Momentum Surfer': 2, 'Swing Trader': 2, 'Golden Cross Hunter': 2, 'Volume Breakout': 2, 'Trend Following': 1 },
    c: { 'Classic Balanced': 3, 'Swing Trader': 1, 'Trend Following': 1, 'Golden Cross Hunter': 1 },
    d: { 'Sector Rotation': 3, 'Conservative Long-Term': 3, 'Tactical Asset Allocation': 3, 'Classic Balanced': 1 },
  },
  // Q5: experience
  {
    a: { 'RSI Mean Reversion': 2, 'High Frequency Scalp': 2, 'Volatility Filter': 2, 'Golden Cross Hunter': 1, 'Earnings Season': 1 },
    b: { 'Momentum Surfer': 1, 'Swing Trader': 1, 'Trend Following': 1, 'Volume Breakout': 1, 'Oversold Bounce': 1 },
    c: { 'Classic Balanced': 2, 'Sector Rotation': 1, 'Oversold Bounce': 1, 'Conservative Long-Term': 1, 'Tactical Asset Allocation': 1 },
    d: { 'Conservative Long-Term': 2, 'Tactical Asset Allocation': 2, 'Classic Balanced': 2, 'Sector Rotation': 1 },
  },
];

// Highest score each strategy can get
export const QUIZ_MAX_SCORES = {
  'Classic Balanced':        9,
  'Golden Cross Hunter':     9,
  'Swing Trader':           10,
  'Trend Following':         8,
  'Momentum Surfer':        12,
  'Volume Breakout':        10,
  'RSI Mean Reversion':     14,
  'Oversold Bounce':        11,
  'Earnings Season':         8,
  'Sector Rotation':        11,
  'Conservative Long-Term': 14,
  'Tactical Asset Allocation': 14,
  'High Frequency Scalp':   13,
  'Volatility Filter':       9,
};

export const OPT_QUIZ_QUESTIONS = [
  {
    q: 'What is your directional view on the underlying?',
    hint: 'The most important factor — your bias directly determines which strategies qualify.',
    options: [
      { id: 'a', text: 'Strongly Bullish — expecting a significant upward move' },
      { id: 'b', text: 'Moderately Bullish — slight bullish lean; OK if it goes sideways' },
      { id: 'c', text: 'Neutral / Sideways — expecting little to no price movement' },
      { id: 'd', text: 'Moderately Bearish — slight bearish lean; OK if it stays flat' },
      { id: 'e', text: 'Strongly Bearish — expecting a significant downward move' },
    ],
  },
  {
    q: 'How much capital are you allocating to this trade?',
    hint: 'Some strategies require more capital or margin approval to execute properly.',
    options: [
      { id: 'a', text: 'Under $500' },
      { id: 'b', text: '$500 – $2,500' },
      { id: 'c', text: '$2,500 – $10,000' },
      { id: 'd', text: 'Over $10,000' },
    ],
  },
  {
    q: 'What is your risk tolerance for this trade?',
    hint: '"Undefined" risk means losses can exceed the premium collected — e.g., selling naked options.',
    options: [
      { id: 'a', text: 'Strictly defined — only strategies with a hard cap on maximum loss' },
      { id: 'b', text: 'Defined but wide — accept ratio spreads with limited additional downside' },
      { id: 'c', text: 'Undefined — willing to accept assignment or margin calls if managed actively' },
    ],
  },
  {
    q: 'How would you describe the current volatility environment?',
    hint: 'IV is how big a move option prices are bracing for. High IV means options are expensive.',
    options: [
      { id: 'a', text: 'Low / Normal IV — options are cheap, IV level below 30' },
      { id: 'b', text: 'Elevated IV — approaching a catalyst event (earnings, Fed meeting, data release)' },
      { id: 'c', text: 'Post-event crush — IV spike just occurred; expecting rapid contraction' },
    ],
  },
  {
    q: 'What is your preferred time horizon and monitoring frequency?',
    hint: 'Longer DTE requires less monitoring but ties up capital longer.',
    options: [
      { id: 'a', text: 'Intraday / Short-term — 0–7 DTE, monitor daily' },
      { id: 'b', text: 'Swing — 30–45 DTE, check a few times per week' },
      { id: 'c', text: 'Long-term — 90+ DTE (LEAPS), monthly monitoring is fine' },
    ],
  },
  {
    q: 'What is your primary trading objective?',
    hint: "Different objectives fundamentally change which strategy fits best.",
    options: [
      { id: 'a', text: 'Consistent premium income — generate steady cash flow from my account' },
      { id: 'b', text: 'Leveraged capital growth — maximize gains on a high-conviction directional move' },
      { id: 'c', text: 'Hedging — reduce risk on an existing stock or portfolio position' },
      { id: 'd', text: 'Acquiring stock at a discount — use The Wheel to buy shares below market' },
    ],
  },
  {
    q: 'Which Greeks characteristic do you most want to trade?',
    hint: 'This reveals whether you profit from time passing, direction, or volatility changing.',
    options: [
      { id: 'a', text: 'Time Decay (Theta) — want time passing to work in my favor' },
      { id: 'b', text: 'Directional Momentum (Delta) — want to profit from a price move' },
      { id: 'c', text: 'Volatility Expansion (Vega) — want to profit from an IV spike' },
      { id: 'd', text: 'Volatility Contraction (−Vega) — want to profit from IV collapsing' },
    ],
  },
];
