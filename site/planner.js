/* Specials Planner — cart planning logic (shared by the page and its tests).
 *
 * Savings-maximiser rules for one item
 *   rate        = units used per day (e.g. 2 per week = 0.286/day)
 *   gap         = typical days between the start of one special and the next
 *                 (median gap, or the 80th-percentile gap in "cautious" mode)
 *   stock limit = min(shelf life, max stockpile weeks)
 *
 *   On special now      -> buy enough to last until the first shopping trip that
 *                          falls in the next expected special, minus what's on hand,
 *                          capped at the stock limit.
 *   Pattern, not on sale -> buy only what's needed until the next shop; show how
 *                          many to buy when the special returns.
 *   No reliable pattern -> buy as needed.
 * Dates are ISO strings (YYYY-MM-DD); arithmetic is done in UTC days.
 */
(function (root) {
  'use strict';
  const PERIOD_DAYS = { day: 1, week: 7, fortnight: 14, month: 365.25 / 12, year: 365.25 };
  const DAY = 86400000;
  const ceil0 = (x) => Math.max(0, Math.ceil(x - 1e-9));
  const roundupToTrip = (days, shop) => Math.max(1, Math.ceil(days / shop)) * shop;
  const toUTC = (iso) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
  const isoFromUTC = (ms) => new Date(ms).toISOString().slice(0, 10);
  const addDays = (iso, n) => isoFromUTC(toUTC(iso) + n * DAY);
  const diffDays = (a, b) => Math.round((toUTC(a) - toUTC(b)) / DAY); // a - b
  const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const shortDate = (iso) => { const d = new Date(toUTC(iso)); return `${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
  const round2 = (x) => Math.round(x * 100) / 100;

  function planMaximiserItem(p, item, settings, today) {
    if (!p) return { status: 'missing', buyNow: 0, reason: 'This product is no longer in the Woolworths data.' };
    const usage = Number(item.usageQty) || 0;
    const rate = usage / (PERIOD_DAYS[item.usagePeriod] || 7);
    const onHand = Math.max(0, Number(item.onHand) || 0);
    const shelf = Number(item.shelfLifeDays) || null;
    const shop = Math.max(1, Math.round(Number(settings.shopEveryDays) || 7));
    let capDays = (Number(settings.maxStockWeeks) || 12) * 7;
    if (shelf) capDays = Math.min(capDays, shelf);
    const cautious = settings.gapMode === 'cautious';
    let gap = cautious ? (p.p80Gap || p.medianGap) : p.medianGap;
    if (!p.confidence) gap = null;
    const price = p.price;
    const regular = p.regular || p.price;
    const out = { rate, gapUsed: gap, capDays, price, regular };

    if (rate <= 0) return { ...out, status: 'no-usage', buyNow: 0, reason: 'Set how much you use to get a recommendation.' };

    let yearly = null;
    if (gap && p.typicalSalePrice && regular > p.typicalSalePrice) {
      yearly = round2(rate * 365.25 * Math.min(1, capDays / gap) * (regular - p.typicalSalePrice));
    }
    out.yearlySaving = yearly;
    const weeks = String(Math.round((capDays / 7) * 10) / 10);

    if (p.onSale) {
      let nextStart = null;
      let cover;
      if (gap) {
        nextStart = addDays(p.saleStart, gap);
        if (diffDays(nextStart, today) <= 0) nextStart = addDays(today, gap);
        cover = roundupToTrip(diffDays(nextStart, today), shop);
      } else {
        cover = capDays;
      }
      const capped = cover > capDays;
      cover = Math.min(cover, capDays);
      const buy = ceil0(rate * cover - onHand);
      let reason;
      if (!nextStart) {
        reason = buy ? `On special, and specials on this item are rare — buy ${buy} to stock up to your ${weeks}-week limit.`
          : `On special, but you already hold your ${weeks}-week stock limit.`;
      } else {
        const until = `the next expected special (~${shortDate(nextStart)})`;
        const note = capped ? `, capped at ${weeks} weeks of stock` : '';
        reason = buy ? `On special now — buy ${buy} to last until ${until}${note}.`
          : `On special now, but what you have on hand already lasts until ${until}${note}.`;
      }
      return { ...out, status: 'on-sale', buyNow: buy, coverDays: cover, nextSale: nextStart,
        costNow: round2(buy * price), savingNow: round2(buy * (regular - price)), reason };
    }

    const needNow = ceil0(rate * shop - onHand);
    if (gap && p.lastSaleStart) {
      const nextStart = addDays(p.lastSaleStart, gap);
      const saleQty = ceil0(rate * Math.min(roundupToTrip(gap, shop), capDays));
      const days = diffDays(nextStart, today);
      if (days <= 0) {
        return { ...out, status: 'due', buyNow: needNow, nextSale: nextStart, saleBuyQty: saleQty,
          costNow: round2(needNow * price), savingNow: 0,
          reason: `Special is due any time (usually every ~${gap} days). Buy only ${needNow} to get you to your next shop, then ${saleQty} when it's on special.` };
      }
      return { ...out, status: 'wait', buyNow: needNow, nextSale: nextStart, saleBuyQty: saleQty,
        costNow: round2(needNow * price), savingNow: 0,
        reason: `Not on special. Next special expected ~${shortDate(nextStart)} (in ${days} day${days === 1 ? '' : 's'}). Buy ${needNow} for now, then ${saleQty} when it's on special.` };
    }
    const reason = (p.saleCount === 0 && (p.historyDays || 0) >= 60)
      ? `Not seen on special in the last ${p.historyDays} days — buy as needed (${needNow} until your next shop).`
      : `No reliable special pattern yet — buy as needed (${needNow} until your next shop).`;
    return { ...out, status: 'no-pattern', buyNow: needNow, costNow: round2(needNow * price), savingNow: 0, reason };
  }

  function planStandardItem(p, item) {
    if (!p) return { status: 'missing', buyNow: 0, reason: 'This product is no longer in the Woolworths data.' };
    const qty = Math.max(0, Math.round(Number(item.qty) || 0));
    const regular = p.regular || p.price;
    return { status: p.onSale ? 'on-sale' : 'regular', buyNow: qty, price: p.price, regular,
      costNow: round2(qty * p.price), savingNow: p.onSale ? round2(qty * (regular - p.price)) : 0 };
  }

  function planCart(cart, productsById, settings, today) {
    let cost = 0, saving = 0, yearly = 0, onSale = 0;
    const lines = (cart.items || []).map((item) => {
      const p = productsById.get(Number(item.productId)) || null;
      const plan = cart.type === 'maximiser' ? planMaximiserItem(p, item, settings, today) : planStandardItem(p, item);
      cost += plan.costNow || 0;
      saving += plan.savingNow || 0;
      yearly += plan.yearlySaving || 0;
      if (p && p.onSale) onSale += 1;
      return { item, product: p, plan };
    });
    return { lines, totals: { costNow: round2(cost), savingNow: round2(saving), yearlySaving: round2(yearly), itemsOnSale: onSale, itemCount: lines.length } };
  }

  root.Planner = { planMaximiserItem, planStandardItem, planCart, addDays, diffDays, shortDate, PERIOD_DAYS };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.Planner;
})(typeof globalThis !== 'undefined' ? globalThis : this);
