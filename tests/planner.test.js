// Run: node tests/planner.test.js   (same cases as test_engine.py's planner tests)
const assert = require('node:assert/strict');
const P = require('../site/planner.js');

const TODAY = '2026-11-16';
const SETTINGS = { shopEveryDays: 7, maxStockWeeks: 12, gapMode: 'typical' };
const base = { regular: 5, typicalSalePrice: 2.5, medianGap: 28, p80Gap: 28, confidence: 'high', saleCount: 13, historyDays: 365 };
const onSale = { ...base, price: 2.5, onSale: true, saleStart: P.addDays(TODAY, -3), lastSaleStart: P.addDays(TODAY, -3) };
const notOnSale = { ...base, price: 5, onSale: false, lastSaleStart: P.addDays(TODAY, -10) };
const item = (o = {}) => ({ usageQty: 2, usagePeriod: 'week', onHand: 0, shelfLifeDays: null, ...o });

let n = 0;
const t = (name, fn) => { fn(); n++; console.log('ok -', name); };

t('on special: buy until the next special', () => {
  const r = P.planMaximiserItem(onSale, item(), SETTINGS, TODAY);
  assert.equal(r.status, 'on-sale'); assert.equal(r.coverDays, 28); assert.equal(r.buyNow, 8); assert.equal(r.savingNow, 20);
});
t('on hand reduces purchase', () => assert.equal(P.planMaximiserItem(onSale, item({ onHand: 3 }), SETTINGS, TODAY).buyNow, 5));
t('shelf life caps purchase', () => {
  const r = P.planMaximiserItem(onSale, item({ shelfLifeDays: 10 }), SETTINGS, TODAY);
  assert.equal(r.coverDays, 10); assert.equal(r.buyNow, 3);
});
t('not on special: wait', () => {
  const r = P.planMaximiserItem(notOnSale, item(), SETTINGS, TODAY);
  assert.ok(['wait', 'due'].includes(r.status)); assert.equal(r.buyNow, 2); assert.equal(r.saleBuyQty, 8);
});
t('monthly usage', () => assert.equal(P.planMaximiserItem(onSale, item({ usageQty: 1, usagePeriod: 'month' }), SETTINGS, TODAY).buyNow, 1));
t('no usage', () => assert.equal(P.planMaximiserItem(notOnSale, item({ usageQty: 0 }), SETTINGS, TODAY).status, 'no-usage'));
t('rare special stocks to limit', () => {
  const r = P.planMaximiserItem({ ...onSale, confidence: null, medianGap: null }, item(), SETTINGS, TODAY);
  assert.equal(r.coverDays, 84); assert.equal(r.buyNow, 24);
});
t('standard item', () => {
  const r = P.planStandardItem(onSale, { qty: 3 });
  assert.equal(r.costNow, 7.5); assert.equal(r.savingNow, 7.5);
});
t('cart totals', () => {
  const products = new Map([[1, { ...onSale, id: 1 }], [2, { ...notOnSale, id: 2 }]]);
  const v = P.planCart({ type: 'maximiser', items: [{ productId: 1, ...item() }, { productId: 2, ...item() }] }, products, SETTINGS, TODAY);
  assert.equal(v.totals.costNow, 8 * 2.5 + 2 * 5); assert.equal(v.totals.itemsOnSale, 1);
});
console.log(`${n} tests passed`);
