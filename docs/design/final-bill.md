# Final bill

![On a phone: the form of the final bill, the question before it is made, and the bill once it is made](final-bill.png)

Made-up data. What each part may show: `docs/rules/bills.md`. The other
decisions: `docs/DESIGN.md`, The screens.

- **The page is the sum itself,** in one column that adds up downwards: the rent, the
  extra charges, what is missing or broken, the discount, the round-off, and the
  total as the biggest thing. It can be checked by eye, as on paper.
- **The server adds up while a person types.** Only the sums change, never a box, so
  nothing moves under a finger. While a box is wrong there is no total at all, and
  the page says which box it is.
- **The round-off is picked from the totals it gives,** ₹34,140 or ₹34,150. Nobody
  types a minus, or works out what 3 rupees less makes.
- **Making the bill asks first, with every sum again.** The bill cannot be changed
  after it, and it takes pieces out of the stock. When something moved meanwhile,
  like a piece that came back, the question returns with the new total.
- **Save the charges stands under it,** for a charge that is known before the bill is
  due.
- **Once it is made the balance is the biggest thing,** because that is what is left to
  do. The paper stands under it as it prints, and Cancel last, as plain red words.
