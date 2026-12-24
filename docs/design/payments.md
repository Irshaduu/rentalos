# Payments

![On a phone: the Money card of a booking, the box Add payment, and the box Correct a payment](payments.png)

Made-up data. What each part may show: `docs/rules/bills.md`. The other
decisions: `docs/DESIGN.md`, The screens.

- **The money adds up downwards:** the rent and the extra charges, less each payment,
  and what is still to pay as the biggest number. Once the final bill is made it is
  everything on the bill, less each payment, and the balance. The Accountant can check it by eye.
- **One tap fills in the usual amount,** which is all that is still to pay. The button
  says what it is: the whole rent, the rent and charges, the rest, or the balance. The
  server gives the amount, and the person still saves it.
- **A second way is behind one tap,** because most payments are made in one. Once it
  is open it stays open, so nothing typed there is ever sent unseen.
- **A tap on a payment corrects it.** What was wrong is picked from a list. For a
  cheque that came back there is no right payment to type, so its boxes go.
- **A corrected payment never disappears.** It stands crossed out behind one tap,
  with who typed it, who corrected it, when and why.
