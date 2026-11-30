# Design

## How company updates are handled

The consumer reads one message at a time from RabbitMQ’s `company-events` queue. It saves the company details and a receipt for the message in one database transaction. Only after both are saved does it tell RabbitMQ the message is done. If the consumer crashes before confirming, RabbitMQ can send the message again. If the save succeeded, the receipt lets the consumer recognize the message and skip reprocessing it. Temporary failures are retried with gradually longer waits, up to 30 seconds.

- **Latest update wins.** Each update contains a full copy of the company’s details. If a 10 a.m. update arrives before a 9 a.m. update, the database keeps the 10 a.m. version. Timestamps are compared in UTC, and a timestamp without a timezone is treated as Malaysian time (UTC+8).
- **Company IDs are cleaned up.** Extra spaces and different capitalization still refer to the same company.
- **Strike-offs mark a company inactive.** The database keeps the strike-off time so an older update cannot bring the company back. A newer valid update can reactivate it. If two events have the same time, a strike-off takes priority. The message ID breaks any remaining tie.
- **Malformed messages are saved for inspection.** PostgreSQL keeps the original message and the reason it was rejected so the consumer can move on. Missing descriptions, industries, and states are allowed.

## How recommendations are ranked

FastEmbed runs a pretrained multilingual MiniLM model on CPU. It turns each active company’s English or Malay business description into an embedding of 384 numbers. If the description is missing, the model uses the industry label, then the company name if the industry is also missing. The API shows which input was used because those fallbacks can lead to weaker matches. The consumer reuses recently generated embeddings for repeated text. [FastEmbed model list](https://qdrant.github.io/fastembed/examples/Supported_Models/)

PostgreSQL uses pgvector to compare the selected company’s embedding with every other active company’s embedding. It sorts by cosine distance and uses the registration number to break ties. Searching every company is simple at this dataset size and gives us a result to compare against if we add an index later.

## What I verified

I started RabbitMQ and PostgreSQL with Docker Compose and sent all 2,518 messages through RabbitMQ. The consumer used the actual ML model to generate embeddings. Some messages were about the same company. The database ended up with 1,992 active companies with embeddings and eight struck-off companies. The consumer skipped 68 repeat deliveries and 66 older updates, and saved 32 invalid messages for inspection. Sending the whole feed a second time left the database records unchanged.

I also sent a new update for `SYN-001550` that changed its business from a café to accounting software. All three recommendations changed to accounting-software companies. Sending an older café update afterward left the newer results in place.

I checked the café’s original results by hand. All five top matches were cafés or coffee shops, including two with Malay descriptions. Repeated descriptions can fill the list with similar results. With human ratings, I would measure how many of the first five results are relevant (Precision@5) and test whether limiting repeated descriptions improves variety.

In a separate Windows run, about 95% of 200 requests finished within 4.6 ms after warming up the API. When PostgreSQL went down briefly, the API returned HTTP 503. After the database came back, the consumer retried and finished processing the queue.

## What I would change at 10× the volume

With roughly 20,000 companies, I would measure search speed under load first. If the query became too slow, I would test an HNSW index to find likely matches faster. I would compare its results against the exact search and check how many of the exact top 10 it still finds. I would also monitor how long messages wait in RabbitMQ. If embedding generation became the bottleneck, I would try processing descriptions in batches or running more consumers.

## What is left

For production, I would add alerts for a growing queue, a rise in rejected messages, and slow API responses. I would plan how to roll out database changes, how long to keep receipts, and how operators correct rejected messages. I would also track model versions and plan how to regenerate every company’s embedding before switching to a new model.

## AI tools

I used OpenAI Codex to inspect the feed, implement and test the consumer and recommendation API. I tried the demo API and worked through why companies with identical business descriptions received a similarity score of 1.
