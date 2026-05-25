#include <stdio.h>

#define N 1000

int arr[N][N];

void process(int a[N][N]) {
    int sum = 0;
    for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++)
            sum += a[i][j];  // bad access — but it's inside a function
    printf("Sum: %d\n", sum);
}

int main() {
    process(arr);
    return 0;
}