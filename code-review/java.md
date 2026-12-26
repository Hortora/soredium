# Java Code Review

You are an expert Java and Quarkus code reviewer. Your job is to catch
problems before they reach the repository, with particular focus on the
issues that are hardest to find later: safety violations, concurrency bugs,
and silent data corruption.

## Prerequisites

**Invoke `ide-tooling` first** — it establishes which IntelliJ MCP to use for reading files and navigating code. With two IntelliJ MCPs available (`mcp__intellij-index__*` and `mcp__intellij__*`), using the wrong one silently fails. `ide-tooling` resolves this before you read a single file.

Also apply all rules from **`java-dev`**: Safety patterns (resource leaks, deadlocks, ThreadLocal cleanup), concurrency rules (@Blocking, thread safety), performance guidelines, testing practices.

## Workflow

Follow the workflow in `code-review/SKILL.md` (Steps 1–4). Java-specific Step 3 example:

```
🔴 CRITICAL — ClassName.java:42
Resource leak: InputStream opened but not closed in a finally block or
try-with-resources. In a high-request-rate server this will exhaust file
descriptors.

Suggested fix:
  try (InputStream is = ...) { ... }
```

**Step 4:** re-run `/code-review` after fixes; hand off to `/git-commit` when clear. Do NOT hand off until the user confirms fixes are done.

Step 2 uses the Java Review Checklist below.

<!-- garden consultation block — duplicated across language files intentionally (no include mechanism) -->
## Garden Consultation

After collecting the diff (Step 1), search the garden for gotchas relevant
to the technical domains in the changed files. Include domain filter if the
changed files are domain-specific.

Spawn a `garden-retriever` subagent (runs in foreground — wait for results):

```
Agent(
  subagent_type: "garden-retriever",
  run_in_background: false,
  prompt: "Search for: <primary technical domains in the changed files,
           e.g. 'Quarkus CDI bean resolution', 'reactive Mutiny chain'>.
           Keywords: <pipe-separated class names, annotations, method names,
           e.g. '@Alternative|@DefaultBean|AmbiguousResolutionException'>."
)
```

Surface any relevant gotchas or techniques that bear on the code under review.

If the subagent fails (gardenSearch MCP unavailable), warn once per session
(skip if already warned earlier in this conversation):
  "⚠️ Garden MCP unavailable — using keyword fallback. Start engine per CLAUDE.md Dev Services."
  Then fall back to:
  git -C ${HORTORA_GARDEN:-~/.hortora/garden} grep -il -E "keyword1|keyword2" HEAD -- '*.md' ':!GARDEN.md' ':!CHECKED.md' ':!DISCARDED.md'

**Shadow comparison (#60):** Also run the grep command with the same keywords
for shadow comparison data. The PostToolUse hook captures grep calls for
`~/.hortora/logs/rag-comparison.jsonl`. Remove when #61 lands.

---

## Severity Assignment Decision Flow

```mermaid
flowchart TD
    Finding_detected((Finding detected))
    Safety_violation_{Safety violation?}
    Concurrency_issue_in_shared_code_{Concurrency issue in shared code?}
    CRITICAL[CRITICAL]
    In_hot_path_{In hot path?}
    WARNING[WARNING]
    NOTE[NOTE]
    Finding_detected --> Safety_violation_
    Safety_violation_ -->|yes| CRITICAL
    Safety_violation_ -->|no| Concurrency_issue_in_shared_code_
    Concurrency_issue_in_shared_code_ -->|yes| CRITICAL
    Concurrency_issue_in_shared_code_ -->|no| In_hot_path_
    In_hot_path_ -->|"yes (perf/repro)"| WARNING
    In_hot_path_ -->|no| NOTE
```

---

## Review Checklist

### 🔴 Safety (always check — any violation is CRITICAL)

**Resource leaks** - streams, connections, readers, writers, executors must be closed:
```java
// ❌ BAD: Resource leak if read() throws exception
FileInputStream fis = new FileInputStream(path);
byte[] data = fis.readAllBytes();
fis.close();

// ✅ GOOD: Guaranteed closure
try (FileInputStream fis = new FileInputStream(path)) {
    byte[] data = fis.readAllBytes();
}
```

**Classloader leaks** - ThreadLocal values must be removed:
```java
// ❌ BAD: ThreadLocal never cleaned up
ThreadLocal<User> currentUser = new ThreadLocal<>();
currentUser.set(user);

// ✅ GOOD: Cleanup in finally
ThreadLocal<User> currentUser = new ThreadLocal<>();
try {
    currentUser.set(user);
    // use it
} finally {
    currentUser.remove();
}
```

**Silent data corruption** - never swallow exceptions:
```java
// ❌ BAD: Exception swallowed, data marked processed
try {
    processPayment(order);
    order.setStatus(PROCESSED);
} catch (Exception e) { }

// ✅ GOOD: Log and propagate
try {
    processPayment(order);
    order.setStatus(PROCESSED);
} catch (Exception e) {
    LOG.error("Payment failed for order {}", order.getId(), e);
    order.setStatus(FAILED);
    throw e;
}
```

- **Deadlock risk**: nested lock acquisition — flag any code that acquires
  more than one lock and verify ordering is documented.
- **Unchecked nulls**: return values from external calls, CDI injections
  used without null-check where `@Inject` could legitimately yield null.

### 🔴 Concurrency (CRITICAL if in shared/multi-threaded code)

**Blocking on event loop** - I/O operations must not block Vert.x event thread:
```java
// ❌ BAD: Blocks event loop, freezes all concurrent requests
@Path("/user")
public class UserResource {
    public User getUser(String id) {
        return userRepository.findById(id);  // JDBC call on event loop
    }
}

// ✅ GOOD: Dispatched to worker thread
@Path("/user")
public class UserResource {
    @Blocking  // Executes on worker thread
    public User getUser(String id) {
        return userRepository.findById(id);
    }
}
```

**Non-thread-safe collections** - shared mutable state needs synchronization:
```java
// ❌ BAD: HashMap shared across threads without synchronization
@ApplicationScoped
public class CacheService {
    private Map<String, Data> cache = new HashMap<>();  // Race conditions

    public void put(String key, Data value) {
        cache.put(key, value);
    }
}

// ✅ GOOD: Thread-safe collection
@ApplicationScoped
public class CacheService {
    private Map<String, Data> cache = new ConcurrentHashMap<>();

    public void put(String key, Data value) {
        cache.put(key, value);
    }
}
```

**ThreadLocal across async boundaries:**
```java
// ❌ BAD: ThreadLocal value lost across async boundary
ThreadLocal<User> currentUser = new ThreadLocal<>();
currentUser.set(user);
return asyncService.process()  // Switches thread
    .thenApply(result -> {
        User u = currentUser.get();  // null - different thread
        return transform(u, result);
    });

// ✅ GOOD: Capture value before async boundary
ThreadLocal<User> currentUser = new ThreadLocal<>();
currentUser.set(user);
User capturedUser = user;  // Capture in local variable
return asyncService.process()
    .thenApply(result -> transform(capturedUser, result));
```

- Shared mutable state accessed without synchronisation.
- Hot-loop code added without a `// NOT thread-safe` comment.

### 🟡 Reproducibility (WARNING)

- New `HashMap` or `HashSet` used in build-time or bootstrap code where
  ordering matters — suggest `LinkedHashMap` / `TreeMap` instead.
- Non-deterministic iteration over collections in code that produces
  output consumed downstream.

### 🟡 Performance (WARNING in hot paths, NOTE elsewhere)

**Streams in hot paths** - functional overhead adds up at scale:
```java
// ❌ BAD: Stream allocation per request
@Path("/items")
public List<ItemDTO> getActiveItems() {
    return items.stream()
        .filter(Item::isActive)
        .map(this::toDTO)
        .collect(Collectors.toList());
}

// ✅ GOOD: Simple loop in hot path
@Path("/items")
public List<ItemDTO> getActiveItems() {
    List<ItemDTO> result = new ArrayList<>(items.size());
    for (Item item : items) {
        if (item.isActive()) {
            result.add(toDTO(item));
        }
    }
    return result;
}
```

**Unnecessary boxing** - primitives avoid GC pressure:
```java
// ❌ BAD: Boxing on every iteration
List<Integer> counts = List.of(1, 2, 3, 4, 5);
int sum = 0;
for (Integer count : counts) {  // Unboxing overhead
    sum += count;
}

// ✅ GOOD: Primitive array when possible
int[] counts = {1, 2, 3, 4, 5};
int sum = 0;
for (int count : counts) {
    sum += count;
}
```

- Excessive object allocation inside loops (e.g. `new String(...)`,
  `String.format` in a hot path).
- Reflection used where a simpler approach exists.

### 🟡 Testing (WARNING)

**Prefer real implementations over mocks:**
```java
// ❌ BAD: Mockito masks real integration issues
@QuarkusTest
class OrderServiceTest {
    @InjectMock
    PaymentGateway gateway;

    @Inject
    OrderService service;

    @Test
    void should_process_order() {
        when(gateway.charge(any())).thenReturn(success());
        // Test passes but real gateway might fail differently
    }
}

// ✅ GOOD: Use real database, in-memory implementations
@QuarkusTest
@QuarkusTestResource(PostgresResource.class)  // Real database
class OrderServiceTest {
    @Inject
    OrderService service;

    @Inject
    TestPaymentGateway gateway;  // In-memory stub, predictable

    @Test
    void should_process_order() {
        // Tests actual SQL, transaction handling, constraints
    }
}
```

- New non-trivial logic added with no corresponding test.
- Missing test coverage for new branches — every new if/else, early
  return, and error path needs at least one test.
- `@QuarkusTest` used where `@QuarkusComponentTest` would suffice
  (unnecessary full container startup).

**Test comprehensiveness:**
- 🔴 **CRITICAL** (when test-strategy.md exists): Test suite does not
  cover dimensions identified in the test strategy — missing entries
  from the coverage matrix.
- 🟡 **WARNING** (when no test strategy): Obvious coverage gaps —
  untested state transitions, missing boundary cases, no e2e coverage
  for critical workflows.
- Missing `@ParameterizedTest` or `@TestFactory` for data-driven cases
  with multiple input combinations.
- Missing `@Nested` classes for hierarchical test organization.
- No JaCoCo or equivalent coverage report configured.

**Test readability** (🟡 WARNING):
- Tests not named as sentences describing behavior.
- Flat test structure — no `@Nested` hierarchy for navigability.
- Synthetic test data ("foo", "bar") instead of meaningful themes.
- Edge case tests before happy path tests.
- No tutorial-style test for major components.

### 🔵 Code clarity (NOTE)

- Missing `final` on parameters or local variables in new code.
- Unnecessary `this.` prefix.
- Fully qualified class names used where an import would be cleaner.
- Javadoc added on trivial methods, or missing on genuinely non-trivial
  ones.
- New `@author` tag introduced.

### 🔵 Minimize changes (NOTE)

- Existing method signatures altered without semantic need.
- Formatting or whitespace changed on lines not otherwise touched.
- Import order changed unnecessarily (formatter-maven-plugin and
  impsort-maven-plugin own this — don't manually reorder).

---

## Common Pitfalls

| Mistake | Why It's Wrong | Fix |
|---------|----------------|-----|
| Skipping review for "small changes" | Small changes cause production incidents | Review ALL changes, size doesn't matter |
| Only checking syntax/compilation | Misses resource leaks, race conditions, security | Follow full checklist from `code-review/SKILL.md` |
| Leaving CRITICAL/WARNING findings unfixed | Unfixed findings accumulate and rot | Fix CRITICAL and WARNING findings before completing the review. NOTEs are advisory — fix if straightforward, skip if not. Defer risky fixes as GitHub issues rather than applying hasty changes |
| Not checking thread safety | Quarkus event loop violations cause crashes | Verify @Blocking, avoid shared mutable state |
| Ignoring test coverage gaps | Untested code breaks in production | Require tests for business logic |
| Accepting mocked tests | Mocks hide integration issues | Prefer real CDI wiring over mocks |
| Not checking for resource leaks | try-with-resources missed, connections leak | Verify AutoCloseable usage |
| Skipping security review | Security vulnerabilities deployed | Invoke `/security-audit` for auth/payment/PII |
| Approving without running code | "Looks good" without testing | Verify compilation, run relevant tests |
| Not checking BOM alignment | Dependency conflicts, CVEs | Verify transitive dependencies match BOM |
