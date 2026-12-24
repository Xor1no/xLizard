template <typename T>
auto trailing_requires(T x) -> int requires requires { sizeof(T); } {
    if (x) {
        return 1;
    }
    return 0;
}

int explicit_lambda() {
    auto f = []<typename T>(T&& x) { return x; };
    return f(1);
}

struct S {
    friend int friendly(int x) { return x ? 1 : 0; }
    int member() { return 1; }
};
