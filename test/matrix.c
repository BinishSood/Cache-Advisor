#include <stdio.h>

#define N 1000

int arr[N][N];

int main() {
    int sum = 0;

    // BAD: column-major access on a row-major array
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += arr[i][j];

    printf("Sum: %d\n", sum);
    return 0;
}