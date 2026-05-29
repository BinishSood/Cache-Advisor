#include <iostream>
#define N 1000

int arr[N][N];

int main() {
    int sum = 0;
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += arr[i][j];  // bad loop order
    std::cout << sum << std::endl;
    return 0;
}
