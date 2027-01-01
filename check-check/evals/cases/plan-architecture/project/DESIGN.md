# Charging subscriptions through a queue

## Goal

Charge every subscriber on the first of the month. All 1.8 million charges must be sent within one hour, which is 500 a second.

## Design

1. At midnight a job puts one message per subscriber on the `charges` queue. The queue delivers each message at least once.
2. Four workers each take one message at a time and call the payment provider. A call takes about 50 ms.
3. The worker calls `POST /charges` with the customer and the amount. When the call returns, it deletes the message.
4. If a worker crashes or the call times out, the message becomes visible again and another worker takes it.

## Records

Each result is stored in `charge_log`. To limit personal data, rows are deleted after 7 days. Support uses the same table to answer billing questions, which customers may send up to 30 days after a charge.
