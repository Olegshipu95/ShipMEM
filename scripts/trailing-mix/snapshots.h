// Included by the diagnostic benchmark only.
#include <set>

template <class T>
static std::pair<int64_t, int64_t> TrailingValues(const T& order)
{
    if constexpr (requires { order.TrailingDistance(); })
        return {order.TrailingDistance(), order.TrailingStep()};
    else
        return {order.TrailingDistance, order.TrailingStep};
}

static void AddPages(std::set<uintptr_t>& pages, const void* ptr, size_t width)
{
    const auto base = reinterpret_cast<uintptr_t>(ptr);
    for (auto page = base / 4096; page <= (base + width - 1) / 4096; ++page)
        pages.insert(page);
}

template <class T>
static void AddColdPages(std::set<uintptr_t>& pages, const T& order)
{
    if constexpr (requires { order.Trailing.values; })
        if (order.Trailing.values)
            AddPages(pages, order.Trailing.values.get(), sizeof(*order.Trailing.values));
}

static void Snapshot(const MarketManager& market, size_t n)
{
    std::set<uintptr_t> hot, cold;
    size_t count = 0, trailing = 0;
    std::cout << "snapshot " << n << '\n';
    for (const auto* book : market.order_books())
    {
        if (!book) continue;
        std::cout << "book " << book->symbol().Id;
        for (const auto* best : {book->best_bid(), book->best_ask(), book->best_buy_stop(),
                                 book->best_sell_stop(), book->best_trailing_buy_stop(),
                                 book->best_trailing_sell_stop()})
            std::cout << ' ' << bool(best) << ' ' << (best ? best->Price : 0);
        std::cout << '\n';
        unsigned tree = 0;
        for (const auto* levels : {&book->bids(), &book->asks(), &book->buy_stop(),
                                   &book->sell_stop(), &book->trailing_buy_stop(), &book->trailing_sell_stop()})
        {
            for (const auto& level : *levels)
            {
                std::cout << "level " << tree << ' ' << level.Price << ' ' << level.TotalVolume
                          << ' ' << level.HiddenVolume << ' ' << level.VisibleVolume << ' ' << level.Orders << '\n';
                for (const auto& order : level.OrderList)
                {
                    if (market.GetOrder(order.Id) != &order || order.Level != &level)
                        std::abort();
                    auto [distance, step] = TrailingValues(order);
                    if (order.IsTrailingStop() && (distance != 10 || step != 5))
                        std::abort();
                    std::cout << "order " << order << '\n';
                    AddPages(hot, &order, sizeof(order));
                    AddColdPages(cold, order);
                    ++count;
                    trailing += order.IsTrailingStop();
                }
            }
            ++tree;
        }
    }
    if (count != market.orders().size()) std::abort();
    const auto hot_count = hot.size();
    hot.insert(cold.begin(), cold.end());
    std::cerr << "footprint " << n << ' ' << count << ' ' << trailing << ' ' << hot_count
              << ' ' << cold.size() << ' ' << hot.size() << '\n';
}
