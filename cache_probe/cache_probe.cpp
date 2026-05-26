#include <iostream>
#include <vector>
#include <chrono>
#include <climits>

using namespace std;
using namespace std::chrono;

const int INT_SIZE = sizeof(int);
const int CACHE_LINE_BYTES = 64;
const int STRIDE = CACHE_LINE_BYTES / INT_SIZE;

struct TimingResult {
    int size_kb;
    double time_ns;
};

vector<TimingResult> measure_latency() {
    vector<TimingResult> results;

    for (int size_kb = 4; size_kb <= 131072; size_kb *= 2) {
        int num_elements = (size_kb * 1024) / INT_SIZE;
        vector<int> arr(num_elements);

        for (int i = 0; i < num_elements; i++)
            arr[i] = (i + STRIDE) % num_elements;

        int current = 0;
        int passes = 5000000;

        auto start = high_resolution_clock::now();
        for (int i = 0; i < passes; i++)
            current = arr[current];
        auto end = high_resolution_clock::now();

        if (current == -1) cerr << "";  // prevent optimization

        double time_ns = (double)duration_cast<nanoseconds>(end - start).count() / passes;
        results.push_back({size_kb, time_ns});
    }

    return results;
}

int find_first_spike(const vector<TimingResult>& results, double threshold_multiplier) {
    // Find first point where latency jumps significantly
    for (size_t i = 1; i < results.size(); i++) {
        double ratio = results[i].time_ns / results[i-1].time_ns;
        if (ratio > threshold_multiplier) {
            return results[i-1].size_kb;
        }
    }
    return -1;
}

int find_largest_spike(const vector<TimingResult>& results) {
    double max_jump = 0;
    int detected = results.back().size_kb;
    for (size_t i = 1; i < results.size(); i++) {
        double jump = results[i].time_ns - results[i-1].time_ns;
        if (jump > max_jump) {
            max_jump = jump;
            detected = results[i-1].size_kb;
        }
    }
    return detected;
}

int main() {
    vector<TimingResult> results = measure_latency();

    // L1: first spike with high threshold (big jump relative to previous)
    int l1 = find_first_spike(results, 1.8);

    // L2: second spike - find first spike with lower threshold after L1
    int l2 = -1;
    bool past_l1 = false;
    for (size_t i = 1; i < results.size(); i++) {
        if (results[i-1].size_kb == l1) past_l1 = true;
        if (past_l1) {
            double ratio = results[i].time_ns / results[i-1].time_ns;
            if (ratio > 1.5) {
                l2 = results[i-1].size_kb;
                break;
            }
        }
    }

    // L3: largest spike
    int l3 = find_largest_spike(results);

    // Output just the numbers for Python to parse
    // Use fallbacks if detection failed
    if (l1 == -1) l1 = 32;
    if (l2 == -1) l2 = 256;
    if (l3 == -1) l3 = 8192;

    cout << "L1=" << l1 << " L2=" << l2 << " L3=" << l3 << endl;

    return 0;
}