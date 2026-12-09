import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { devicesApi, devicesKeys } from '../../api/devices';

/** The caller's signed-in devices, newest first. */
export function useDevices() {
  return useQuery({ queryKey: devicesKeys.list, queryFn: devicesApi.list });
}

/** Signs a device out, then refreshes the list (also after a 404: the device is already gone). */
export function useRevokeDevice() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => devicesApi.revoke(id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: devicesKeys.list }),
  });
}
