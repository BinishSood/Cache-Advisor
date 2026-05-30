#include <stdio.h>
#define N 1000
int arr[N][N];

int main() {
    int sum = 0;
    for (int i = 0; i < N; i += 2)
        for (int j = 0; j < N; j++)
            sum += arr[i][j];
    printf("%d\n", sum);
    return 0;
}
