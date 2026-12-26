int factory(int x) {
    return x;
}

int (*make_factory(int kind))(int) {
    if (kind) return factory;
    return 0;
}
