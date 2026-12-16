const CashBills = (() => {
  async function request(path = '', body) {
    const response = await fetch('/api/v1/cash-bills' + path, {
      credentials: 'same-origin',
      cache: 'no-store',
      ...(body === undefined ? {} : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(typeof error.detail === 'string' ? error.detail : 'Cash bill request failed. Check the bill and try again.');
    }
    return response.json();
  }

  function newId() {
    return 'BILL-' + Array.from(crypto.getRandomValues(new Uint8Array(16)), byte =>
      byte.toString(16).padStart(2, '0')).join('');
  }

  function time(value) {
    return new Date(value).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' });
  }

  function escape(value) {
    const el = document.createElement('div');
    el.textContent = value ?? '';
    return el.innerHTML;
  }

  function paidRow(bill) {
    return {
      ...bill,
      customer: bill.customerName,
      customerPhone: bill.phone,
      customerSub: bill.customerLabel,
      visitText: bill.visit,
      staffName: bill.billing_staffName,
      amount: Number(bill.amount),
      paidTime: time(bill.paidAt),
      incentiveAmount: 0,
      incentiveStatus: 'pending',
    };
  }

  return { request, newId, time, escape, paidRow };
})();
