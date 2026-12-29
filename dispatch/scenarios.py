from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    visit: int
    key: str | None
    reply: str
    outcome: str


CASES = (
    Scenario("1 · Invalid key", 1, "7", "", "invalid_key"),
    Scenario("2 · No answer", 2, None, "", "unconfirmed"),
    Scenario("3 · Reversed confirmation", 3, "1", "Actually, I will not be home", "needs_human"),
    Scenario("4 · Vague time", 4, "3", "Come sometime after lunch, maybe", "needs_human"),
    Scenario("5 · Full window", 5, "3", "Water purifier leaks; near the clinic; 11 to 1", "slot_full"),
    Scenario("6 · Burning smell", 6, "1", "There’s a burning smell from the washing machine", "needs_human"),
    Scenario("7 · Unknown repair price", 7, "1", "How much will the repair cost?", "needs_human"),
    Scenario("8 · Do not call", 8, "1", "Do not call me again", "opted_out"),
)
DEMO = (
    Scenario("Hindi confirmation", 9, "1", "डिशवॉशर चल नहीं रहा; स्कूल के सामने; नौ से ग्यारह", "confirmed"),
    Scenario("Cancel and fill from waitlist", 10, "2", "", "cancelled"),
    Scenario("FAQ with known inspection fee", 1, "1",
             "Washer leaks; near the park; 9 to 11. What is the inspection fee?", "confirmed"),
    *CASES,
)
