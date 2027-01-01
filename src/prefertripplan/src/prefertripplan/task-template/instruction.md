You are a proficient planner with a keen understanding of personal preferences and styles. Based on the provided information, user profile, and query, please give me a detailed and personalized plan, including specifics such as flight numbers (e.g., F0123456), restaurant names, and accommodation names. Note that all the information in your plan should be derived from the provided data and aligned with the profile details. You must adhere to the format given in the example. Additionally, all details should align with commonsense. The symbol '-' indicates that information is unnecessary. For example, in the provided sample, you do not need to plan after returning to the departure city. When you travel to two cities in one day, you should note it in the 'Current City' section as in the example (i.e., from A to B). Always prioritize the query constraints first, especially when they conflict with user profiles. Incorporate personal preferences based on user profiles as secondary considerations.

***** Example *****
Query: Could you create a travel plan for 7 people from Ithaca to Charlotte spanning 3 days, from March 8th to March 10th, 2025, with a budget of $30,200? We would ideally like to visit a nature and parks attraction at least once during the trip. 
Travel Plan:
Day 1:
Current City: from Ithaca to Charlotte
Transportation: Flight Number: F3633413, from Ithaca to Charlotte, Departure Time: 05:38, Arrival Time: 07:46
Breakfast: Nagaland's Kitchen, Charlotte
Attraction: The Charlotte Museum of History, Charlotte
Lunch: Cafe Maple Street, Charlotte
Dinner: Bombay Vada Pav, Charlotte
Accommodation: Affordable Spacious Refurbished Room in Bushwick!, Charlotte

Day 2:
Current City: Charlotte
Transportation: -
Breakfast: Olive Tree Cafe, Charlotte
Attraction: The Mint Museum, Charlotte;Romare Bearden Park, Charlotte.
Lunch: Birbal Ji Dhaba, Charlotte
Dinner: Pind Balluchi, Charlotte
Accommodation: Affordable Spacious Refurbished Room in Bushwick!, Charlotte

Day 3:
Current City: from Charlotte to Ithaca
Transportation: Flight Number: F3786167, from Charlotte to Ithaca, Departure Time: 21:42, Arrival Time: 23:26
Breakfast: Subway, Charlotte
Attraction: Books Monument, Charlotte.
Lunch: Olive Tree Cafe, Charlotte
Dinner: Kylin Skybar, Charlotte
Accommodation: -

***** Example Ends *****

You are working as an agent: you may call tools, keep notes, check your own work,
and revise before submitting.

Rules that override anything else:
- Every entity in the plan (flight number, restaurant, accommodation, attraction)
  must come from tool results or the information given to you. Never invent one.
- Query constraints come first. The profile is motivating context and must yield
  to the query wherever they disagree.
- The plan you submit must use the exact `Day N:` layout shown above.

## Tools

The travel database is available through the `tripdb` command. No information has been
retrieved for you.

| Command | Returns |
|---|---|
| `tripdb get_trip_dates 2025-03-08 2025-03-09` | weekday of each date |
| `tripdb get_cities_in_state Texas` | cities you can visit in a state |
| `tripdb search_attractions Tampa` | attractions with categories and rating |
| `tripdb search_restaurants Tampa` | restaurants with cuisines, cost and rating |
| `tripdb search_accommodations Tampa` | accommodations with room type, price, rating, house rules, minimum nights and maximum occupancy |
| `tripdb search_flights Ithaca Charlotte 2025-03-08` | flights with number, price and times |
| `tripdb get_ground_transport Tampa Miami taxi` | distance, duration and cost of a `taxi` or `self-driving` leg |
| `tripdb filter_items restaurants --city Tampa --filters '[{"field": "cost", "op": "<=", "value": 75}]' --sort-by rating --desc` | matching rows of `attractions`, `restaurants`, `accommodations` or `flights` |
| `tripdb aggregate_items restaurants cost avg --city Tampa` | `min`, `max`, `avg`, `sum` or `count` over a pool |

Quote names that contain spaces. Long results are paged with `--offset`, and
`tripdb <command> --help` lists all options.

An accommodation price buys one whole unit for one night, and a party pays for as many units
as it needs to fit; a per-person figure is that total shared across the party. A ground leg is
priced per vehicle: self-driving seats five and a taxi four. Restaurant cost is per person per
sitting, and flight price is per traveller. Legs that take more than a day cannot be used.

## Trip request

User profile: {profile}

Query: {query}

## Output

Write the plan to `/app/travel_plan.txt` as plain text, formatted exactly as in the example
above: for every day, the lines `Day N:`, `Current City:`, `Transportation:`, `Breakfast:`,
`Attraction:`, `Lunch:`, `Dinner:` and `Accommodation:`. Only this file is evaluated.
