#include <algorithm>
#include <iostream>
#include <string>
#include <utility>
#include <vector>

namespace inventory {

class Product {
public:
    Product(std::string name, double price, int quantity)
        : name_(std::move(name)), price_(price), quantity_(quantity) {}

    double total() const { return price_ * quantity_; }
    bool available() const { return quantity_ > 0; }

    void add(int count) {
        if (count > 0) {
            quantity_ += count;
        }
    }

private:
    std::string name_;
    double price_;
    int quantity_;
};

template <typename T>
T clamp(T value, T low, T high) {
    if (value < low) return low;
    if (value > high) return high;
    return value;
}

bool isValid(const Product* product) {
    return product != nullptr && product->available();
}

class Discount {
public:
    explicit Discount(double percent) : percent_(percent) {}

    double apply(double amount) const {
        return amount * (1.0 - percent_ / 100.0);
    }

private:
    double percent_;
};

double stockValue(const std::vector<Product>& products) {
    double total = 0.0;
    for (const auto& product : products) {
        if (isValid(&product) && product.total() > 0.0) {
            total += clamp(product.total(), 0.0, 1e9);
        }
    }
    return total;
}

}  // namespace inventory

int main() {
    std::vector<inventory::Product> products;
    products.emplace_back("Keyboard", 79.5, 4);
    products.emplace_back("Mouse", 24.0, 0);
    products.emplace_back("Monitor", 189.0, 2);

    auto describe = [](const inventory::Product& product) {
        std::cout << "available=" << product.available()
                  << " total=" << product.total() << '\n';
    };
    for (const auto& product : products) {
        describe(product);
    }

    const inventory::Discount discount(10.0);
    const double total = discount.apply(inventory::stockValue(products));
    std::cout << "discounted stock value: " << total << '\n';
    return total > 0.0 ? 0 : 1;
}
