#include <vector>
#include <iostream>

#define N 1000

int main() {
    // 2D vector - bad access pattern
    std::vector<std::vector<int>> arr(N, std::vector<int>(N, 0));

    int sum = 0;
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += arr[i][j];  // bad loop order

    std::cout << sum << std::endl;
    return 0;
}
