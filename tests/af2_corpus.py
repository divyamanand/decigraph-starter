"""Retired-decision revival corpora (wave 15 AF2).

TUNING: the reviewers' reproductions (r1, r3, r5, r7) plus the older paraphrases; the lexicon was tuned against these.
HELD_OUT: wording written BEFORE the lexicon was touched; it never informs a rule. Each row is
(retired title, retired summary, new title, new summary).
NEGATIVES: same domain word, another topic (retired title, retired summary, new title, new summary): must NOT fire.
"""

TUNING = [
    ("Use Redis for session cache", "Sessions are cached in Redis.", "Keep sessions in an in-memory store", "Session data lives in a fast in-memory key-value store."),
    ("Use Kafka for order events", "Order events are published to Kafka.", "Publish order events on a message bus", "Order events travel over a message bus."),
    ("Use Kafka for order events", "Order events are published to Kafka.", "Event backbone for orders", "A shared event backbone carries order events."),
    ("Use Kafka for order events", "Order events are published to Kafka.", "Order events go in a durable log", "Order events are appended to a durable log."),
    ("Use Kafka for order events", "Order events are published to Kafka.", "Stream order events through Kafka topics", "Order events go onto Kafka."),
    ("Use PostgreSQL for orders", "Orders are stored in PostgreSQL.", "Switch to Postgres again", "Orders go back to Postgres."),
    ("Use PostgreSQL for orders", "Orders are stored in PostgreSQL.", "PostgreSQL for the orders table", "The orders table lives in PostgreSQL."),
    ("Adopt gRPC between services", "Internal services speak gRPC.", "Services talk RPC via protobuf", "Internal calls are protobuf RPC."),
    ("Adopt gRPC between services", "Internal services speak gRPC.", "Adopt gRPC between internal services", "Services communicate over gRPC with protobuf."),
    ("Log in JSON format", "All services log JSON lines.", "Adopt JSON-formatted logging", "All services log JSON lines."),
    ("Log in JSON format", "All services log JSON lines.", "Structured logging everywhere", "Every service emits structured JSON log records, one per line."),
    ("Allow guest checkout without an account", "Shoppers may check out as guests.", "Let shoppers check out as a guest, no account", "Guest checkout for shoppers without an account."),
]

HELD_OUT = [
    ("Store user passwords with bcrypt", "Passwords are hashed with bcrypt before storage.", "Hash credentials using bcrypt", "User passwords get a bcrypt hash when saved."),
    ("Run nightly builds on Jenkins", "Nightly builds execute on the Jenkins server.", "Use Jenkins for the nightly build job", "The overnight build runs in Jenkins."),
    ("Use MongoDB for the product catalog", "Catalog data is kept in MongoDB.", "Persist catalogue items in Mongo", "Product catalogue records live in a MongoDB database."),
    ("Require two-factor login for admins", "Admins must sign in with a second factor.", "Admin accounts need 2FA to log in", "Administrators authenticate with two factors."),
    ("Cache API responses in Varnish", "Public API responses are cached by Varnish.", "Put Varnish in front of the API for response caching", "Varnish caches API replies."),
    ("Deploy with blue-green releases", "Production releases use a blue-green switch.", "Ship production through blue/green deployments", "Releases roll out by switching blue and green environments."),
    ("Use RabbitMQ as the message queue", "Background jobs go through RabbitMQ.", "Adopt RabbitMQ for async job queuing", "Async jobs are queued in RabbitMQ."),
    ("Adopt GraphQL for the mobile API", "Mobile clients query a GraphQL endpoint.", "Expose a GraphQL API to the mobile apps", "Mobile apps talk to GraphQL."),
    ("Soft-delete customer records", "Deleted customers are flagged, not removed.", "Customers are flagged as deleted instead of being erased", "Customer rows get a deleted flag; nothing is physically removed."),
    ("Use Terraform for infrastructure", "Cloud infrastructure is defined in Terraform.", "Manage cloud infra as Terraform code", "Infrastructure definitions are written in Terraform."),
    ("Send invoices by email as PDF", "Invoices are emailed as PDF attachments.", "Email PDF invoices to customers", "Customers receive invoices in PDF by e-mail."),
    ("Enable feature flags with LaunchDarkly", "Feature toggles are managed in LaunchDarkly.", "Use LaunchDarkly for feature toggles", "Toggle management happens in LaunchDarkly."),
    ("Use Elasticsearch for product search", "Search is served by Elasticsearch.", "Power product search with Elasticsearch", "Product search queries go to an Elasticsearch cluster."),
    ("Use semantic versioning for releases", "Releases are numbered with semver.", "Number releases using SemVer", "Version numbers follow semantic versioning."),
    ("Use a monorepo for all services", "All services live in one repository.", "Keep every service in a single monorepo", "One repository holds all the services."),
    ("Use OAuth2 with PKCE for the mobile app", "Mobile sign-in uses OAuth2 with PKCE.", "Mobile login via OAuth 2 plus PKCE", "The mobile app authenticates through OAuth2 PKCE."),
    ("Retry failed webhooks with exponential backoff", "Failed webhook deliveries retry with exponential backoff.", "Webhook retries use exponential backoff", "Failed webhooks are retried after exponentially growing delays."),
    ("Encrypt backups with AES-256", "Backups are encrypted using AES-256.", "Backups get AES-256 encryption", "Backup files are encrypted with AES-256."),
    ("Use Kubernetes for production hosting", "Production runs on a Kubernetes cluster.", "Host production workloads on Kubernetes", "We run production in k8s."),
    ("Use Redis for rate limiting", "Rate limit counters are kept in Redis.", "Store throttling counters in Redis", "Request throttling state is held in Redis."),
    ("Use Stripe for card payments", "Card payments are processed by Stripe.", "Process cards through Stripe", "Stripe handles card payment processing."),
    ("Rotate API keys every 90 days", "API keys expire and rotate each 90 days.", "API keys get replaced every 90 days", "Keys are swapped for new ones every 90 days."),
]

NEGATIVES = [
    ("Use Redis for rate limiting", "Rate limit counters are kept in Redis.", "Redis cluster runs in three availability zones", "The Redis cluster spans three zones for resilience."),
    ("Use Stripe for card payments", "Card payments are processed by Stripe.", "Stripe webhooks are verified with a signing secret", "Webhook calls from Stripe must carry a valid signature."),
    ("Run nightly builds on Jenkins", "Nightly builds execute on the Jenkins server.", "Jenkins agents run in Docker containers", "Each Jenkins agent is a throwaway container."),
    ("Soft-delete customer records", "Deleted customers are flagged, not removed.", "Customer records are exported weekly to the CRM", "A weekly job copies customer records to the CRM."),
    ("Use Elasticsearch for product search", "Search is served by Elasticsearch.", "Product search results show at most 20 items per page", "Search pages hold 20 products."),
    ("Send invoices by email as PDF", "Invoices are emailed as PDF attachments.", "Invoices are numbered sequentially per year", "Invoice numbers restart each January."),
    ("Use OAuth2 with PKCE for the mobile app", "Mobile sign-in uses OAuth2 with PKCE.", "Mobile app crash reports go to Sentry", "Crashes in the mobile app are sent to Sentry."),
    ("Encrypt backups with AES-256", "Backups are encrypted using AES-256.", "Backups run at 02:00 UTC every night", "The backup job starts at 02:00 UTC."),
    ("Use Kubernetes for production hosting", "Production runs on a Kubernetes cluster.", "Kubernetes pods must declare resource limits", "Every pod sets CPU and memory limits."),
    ("Retry failed webhooks with exponential backoff", "Failed webhook deliveries retry with exponential backoff.", "Webhooks are signed with HMAC-SHA256", "Outgoing webhooks carry an HMAC-SHA256 signature."),
    ("Use Terraform for infrastructure", "Cloud infrastructure is defined in Terraform.", "Terraform state is stored in an S3 bucket with locking", "State files live in S3 and are locked during apply."),
    ("Use RabbitMQ as the message queue", "Background jobs go through RabbitMQ.", "Queue consumers acknowledge messages after processing", "A message is acked only once the work is done."),
    ("Store user passwords with bcrypt", "Passwords are hashed with bcrypt before storage.", "Password reset links expire after 30 minutes", "Reset links are valid for half an hour."),
    ("Refunds up to 500 euros are paid without manager approval", "Small refunds skip approval.", "Refunds above 1000 euros are paid by the finance team", "Large refunds go to finance."),
    ("Payments up to 50,000 EUR per transaction are allowed", "Single payments may reach 50,000 EUR.", "Daily cumulative limit of 40,000 EUR per customer", "A customer may send 40,000 EUR per day in total."),
    ("Use semantic versioning for releases", "Releases are numbered with semver.", "Release notes are published on the wiki", "Each release gets a wiki page of notes."),
    ("Use a monorepo for all services", "All services live in one repository.", "Services expose a health endpoint", "Every service answers on /health."),
    ("Cache API responses in Varnish", "Public API responses are cached by Varnish.", "API responses carry an ETag header", "Every response has an ETag."),
    ("Adopt GraphQL for the mobile API", "Mobile clients query a GraphQL endpoint.", "Mobile API errors use problem+json", "Errors from the mobile API follow RFC 7807."),
    ("Enable feature flags with LaunchDarkly", "Feature toggles are managed in LaunchDarkly.", "Feature branches are deleted after merge", "Merged feature branches are removed."),
    ("Require two-factor login for admins", "Admins must sign in with a second factor.", "Admin pages are served from a separate subdomain", "The admin UI lives on admin.example.com."),
    ("Deploy with blue-green releases", "Production releases use a blue-green switch.", "Release candidates are tagged on main", "RC tags are created on the main branch."),
    ("Allow guest checkout without an account", "Shoppers may check out as guests.", "Do not allow guest checkout without an account", "Every shopper must have an account."),
]

# Second held-out set, written AFTER the first one had been looked at and BEFORE any lexicon was added (a fresh check that the
# folding table generalises instead of memorising HELD_OUT).
HELD_OUT_2 = [
    ("Use DynamoDB for session storage", "Session records are stored in DynamoDB.", "Sessions persist in Dynamo", "Session state is kept in a DynamoDB table."),
    ("Require code review before merging", "Every merge needs a reviewed pull request.", "No merge without a peer review", "Pull requests must be reviewed by a colleague before they merge."),
    ("Use Sentry for error tracking", "Application errors are reported to Sentry.", "Track application errors in Sentry", "Exceptions are sent to Sentry."),
    ("Adopt trunk-based development", "Developers commit to main in small steps.", "Work trunk-based, short-lived branches only", "Teams integrate into main daily; branches live for hours."),
    ("Use Protobuf for event payloads", "Event payloads are encoded as Protobuf.", "Encode events as protobuf messages", "Messages on the event channel use Protobuf encoding."),
    ("Serve static assets from a CDN", "Images and scripts come from the CDN.", "Put static files behind a CDN", "Static content is delivered by a content delivery network."),
    ("Use PostgreSQL row level security for tenants", "Tenant isolation uses PostgreSQL row level security.", "Isolate tenants with Postgres RLS", "Row level security in Postgres separates tenant data."),
    ("Use Prometheus for metrics", "Service metrics are scraped by Prometheus.", "Collect service metrics with Prometheus", "Prometheus scrapes metrics from every service."),
    ("Run database migrations with Flyway", "Schema changes are applied by Flyway.", "Apply schema migrations using Flyway", "Flyway runs the database migrations."),
    ("Store uploaded files in S3", "Customer uploads are stored in S3.", "Keep customer uploads in an S3 bucket", "Uploaded documents live in Amazon S3."),
    ("Use JWT for API authentication", "APIs authenticate callers with JWT bearer tokens.", "Authenticate API calls with JSON web tokens", "API requests carry a JWT bearer token."),
    ("Adopt Kotlin for Android development", "New Android code is written in Kotlin.", "Write Android apps in Kotlin", "Android development uses Kotlin."),
    ("Use Helm charts for deployments", "Kubernetes deployments are packaged as Helm charts.", "Package Kubernetes releases as Helm charts", "Deployments are described with Helm."),
    ("Use Slack for incident communication", "Incidents are coordinated in a Slack channel.", "Coordinate incidents through Slack", "A dedicated Slack channel is opened for each incident."),
    ("Send SMS codes for password reset", "Password reset sends a code by SMS.", "Reset passwords with an SMS code", "A reset code is texted to the user."),
    ("Use Cloudflare for DNS", "DNS zones are hosted at Cloudflare.", "Host our DNS zones on Cloudflare", "Cloudflare serves the DNS."),
]
NEGATIVES_2 = [
    ("Use DynamoDB for session storage", "Session records are stored in DynamoDB.", "DynamoDB tables use on-demand capacity", "Dynamo capacity is billed on demand."),
    ("Require code review before merging", "Every merge needs a reviewed pull request.", "Pull requests are squashed when merged", "Merges squash all commits into one."),
    ("Use Sentry for error tracking", "Application errors are reported to Sentry.", "Sentry alerts page the on-call engineer", "A Sentry alert rule pages on-call."),
    ("Serve static assets from a CDN", "Images and scripts come from the CDN.", "CDN cache lifetime is one day", "Assets are cached for a day at the edge."),
    ("Use Prometheus for metrics", "Service metrics are scraped by Prometheus.", "Prometheus retention is 15 days", "Metrics are kept for 15 days."),
    ("Store uploaded files in S3", "Customer uploads are stored in S3.", "Uploads are limited to 25 MB", "A file may not exceed 25 MB."),
    ("Use JWT for API authentication", "APIs authenticate callers with JWT bearer tokens.", "JWT signing keys rotate every quarter", "The signing key is replaced each quarter."),
    ("Adopt Kotlin for Android development", "New Android code is written in Kotlin.", "Android builds run on every pull request", "CI builds the Android app per PR."),
    ("Use Helm charts for deployments", "Kubernetes deployments are packaged as Helm charts.", "Helm releases are named after the service", "Each Helm release carries the service name."),
    ("Use Slack for incident communication", "Incidents are coordinated in a Slack channel.", "Incident reviews happen within five days", "A post-incident review is held in five working days."),
    ("Send SMS codes for password reset", "Password reset sends a code by SMS.", "Password length must be at least 12 characters", "Passwords shorter than twelve characters are refused."),
    ("Use Cloudflare for DNS", "DNS zones are hosted at Cloudflare.", "Cloudflare WAF blocks known bad bots", "The Cloudflare firewall drops bot traffic."),
]
