# Synthetic synchronization notes

This fixture is original test material. It is not an excerpt from a published book.

## Mutex and RwLock

A mutex serializes access to shared state. An RwLock allows concurrent readers.

The identifier `std::sync::Mutex` is used here so identifier search can be tested.

```rust
fn lock_example(lock: &std::sync::Mutex<u32>) {
    let mut guard = lock.lock().unwrap();
    *guard += 1;
}
```

## Tokio select

`tokio::select!` polls multiple futures. Cancellation safety depends on whether a dropped future leaves a partial operation.

Error code E0277 can appear when a future is not `Send`.
