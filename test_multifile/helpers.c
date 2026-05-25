#include <stdio.h>

#define N 1000

int arr[N][N];

void bad_matrix_sum() {
    int sum = 0;
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += arr[i][j];
    printf("Sum: %d\n", sum);
}