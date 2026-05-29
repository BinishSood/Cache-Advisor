program matrix
    implicit none
    integer, parameter :: N = 1000
    real :: arr(N, N)
    real :: sum
    integer :: i, j

    sum = 0.0
    ! BAD: j is inner loop but arr(i,j) - in Fortran this is column-major access
    do i = 1, N
        do j = 1, N
            sum = sum + arr(i, j)
        end do
    end do

    print *, sum
end program matrix
